"""
ParkEase AI — Booking API Endpoints
Full booking lifecycle: create, confirm, list, get, cancel.

HTTP Status Codes:
    201  Created — booking created successfully
    200  OK — query/action successful
    400  Bad Request — invalid input
    401  Unauthorized — missing/invalid token
    403  Forbidden — user does not own the resource
    404  Not Found — booking/slot not found
    409  Conflict — slot already booked / race condition
    410  Gone — payment TTL expired
    422  Validation Error — schema validation failed
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional

from app.core.config import settings
from app.core.database import get_db
from app.core.security import SlidingWindowRateLimiter
from app.api.deps import get_current_user, get_optional_current_user, STAFF_ROLES, ApiResponse
from app.models.user import User
from app.services.booking_service import BookingService
from app.services.indoor_router import IndoorRouterService
from app.services.self_healing_service import SelfHealingService
from app.schemas.booking import BookingCreateRequest, BookingCancelRequest

router = APIRouter()
booking_ip_limiter = SlidingWindowRateLimiter(
    max_requests=settings.BOOKING_RATE_LIMIT_MAX_REQUESTS,
    window_seconds=60,
)


@router.post(
    "/",
    status_code=status.HTTP_201_CREATED,
    summary="Create a new booking",
    description="Reserves a slot as PENDING_PAYMENT with a 2-minute payment window.",
    response_description="Booking created with payment TTL",
)
async def create_booking(
    payload: BookingCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    ip = request.client.host if request.client else "unknown"
    if not booking_ip_limiter.check_and_record(f"bk:{ip}:{current_user.id}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many booking requests. Please wait a moment.",
        )
    service = BookingService(db)
    booking = await service.create_booking(current_user.id, payload)
    return ApiResponse.created(
        data=booking.model_dump(mode="json"),
        message="Booking created. Complete payment within 2 minutes.",
    )


@router.post(
    "/{booking_id}/confirm",
    summary="Confirm booking after payment",
    description="Transitions PENDING_PAYMENT → CONFIRMED and generates QR gate pass.",
    response_description="Confirmed booking with QR token",
)
async def confirm_booking(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = BookingService(db)
    booking = await service.confirm_after_payment(booking_id, current_user.id)
    return ApiResponse.ok(
        data=booking.model_dump(mode="json"),
        message="Payment confirmed. Your parking slot is reserved!",
    )


@router.get(
    "/my-bookings",
    summary="Get authenticated user's bookings",
    description="Returns bookings categorized as active, past, and cancelled.",
    response_description="Categorized booking lists",
)
async def get_my_bookings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = BookingService(db)
    result = await service.get_my_bookings(current_user.id)
    return ApiResponse.ok(
        data=result.model_dump(mode="json"),
        message="Bookings retrieved",
    )


@router.get(
    "/tenant",
    summary="Get tenant's bookings",
    description="Returns all bookings for the authenticated client admin's facilities.",
)
async def get_tenant_bookings(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if str(current_user.role) not in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff role required")
    if not current_user.tenant_id and str(current_user.role) != "SUPER_ADMIN":
        raise HTTPException(status_code=403, detail="User is not associated with a tenant")
    
    service = BookingService(db)
    result = await service.get_tenant_bookings(current_user.tenant_id)
    page = result[offset : offset + limit]
    return ApiResponse.ok(
        data=[r.model_dump(mode="json") for r in page],
        message="Tenant bookings retrieved",
    )


@router.get(
    "/{booking_id}",
    summary="Get a single booking",
    description="Returns booking details. User must own the booking.",
    response_description="Booking details",
)
async def get_booking(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = BookingService(db)
    booking = await service.get_booking(booking_id, current_user.id)
    return ApiResponse.ok(
        data=booking.model_dump(mode="json"),
        message="Booking retrieved",
    )


@router.post(
    "/{booking_id}/cancel",
    summary="Cancel a booking",
    description="Cancels the booking with an optional reason.",
    response_description="Cancelled booking",
)
async def cancel_booking(
    booking_id: str,
    body: BookingCancelRequest = BookingCancelRequest(),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = BookingService(db)
    booking = await service.cancel_booking(booking_id, current_user.id, body.reason or "User cancelled")
    return ApiResponse.ok(
        data=booking.model_dump(mode="json"),
        message="Booking cancelled",
    )


@router.post(
    "/{booking_id}/checkout",
    summary="Checkout a booking and calculate overstay fee",
    description="Records check_out_time, computes overstay minutes beyond 10-min grace and 1.5x overstay fee, and marks booking COMPLETED.",
    response_description="Completed booking with overstay billing summary",
)
async def checkout_booking(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = BookingService(db)
    booking = await service.checkout_booking(booking_id, current_user)
    return ApiResponse.ok(
        data=booking.model_dump(mode="json"),
        message="Checkout completed",
    )


@router.get(
    "/verify-qr/{booking_id}",
    summary="Verify QR code (redacted for public, full details for owner/security)",
    description="Unauthenticated callers receive {valid, slot_label, start, end}. Authenticated owner/security roles receive owner and vehicle details.",
    response_description="Booking verification data",
)
async def verify_qr(
    booking_id: str,
    viewer: Optional[User] = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Verify a booking QR code with role-aware PII redaction."""
    service = BookingService(db)
    data = await service.get_qr_verification(booking_id, viewer=viewer)
    return ApiResponse.ok(
        data=data,
        message="Booking verification data",
    )


@router.get(
    "/{booking_id}/route",
    summary="Compute A* indoor route to booking slot",
    description="Rasterizes floor layout_json and returns Douglas-Peucker simplified A* route from Entry Gate to the booking's slot.",
)
async def get_booking_route(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    router_svc = IndoorRouterService(db)
    data = await router_svc.compute_booking_route(booking_id, current_user)
    return ApiResponse.ok(
        data=data,
        message="Indoor route computed",
    )


@router.post(
    "/{booking_id}/reallocation/accept",
    summary="Accept a reallocated parking slot",
)
async def accept_booking_reallocation(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = SelfHealingService(db)
    data = await service.accept_reallocation(booking_id, current_user.id)
    return ApiResponse.ok(
        data=data,
        message="Reallocated slot accepted",
    )


@router.post(
    "/{booking_id}/reallocation/decline",
    summary="Decline reallocated slot and request next-best alternative or refund",
)
async def decline_booking_reallocation(
    booking_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = SelfHealingService(db)
    data = await service.decline_reallocation(booking_id, current_user.id)
    return ApiResponse.ok(
        data=data,
        message=data.get("message", "Reallocation decline processed"),
    )


@router.post(
    "/{booking_id}/overstay/settle-cash",
    summary="Staff settles overstay fee in cash at gate",
)
async def settle_overstay_cash(
    booking_id: str,
    complete_exit: bool = False,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = BookingService(db)
    booking = await service.settle_overstay_cash(booking_id, current_user, complete_exit=complete_exit)
    return ApiResponse.ok(
        data=booking.model_dump(mode="json"),
        message="Overstay charges settled in cash",
    )


@router.post(
    "/{booking_id}/admin-override-exit",
    summary="Admin/security override to complete exit without phone/OTP",
)
async def admin_override_exit(
    booking_id: str,
    mark_paid: bool = True,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    service = BookingService(db)
    booking = await service.admin_override_exit(booking_id, current_user, mark_paid=mark_paid)
    return ApiResponse.ok(
        data=booking.model_dump(mode="json"),
        message="Admin exit override completed",
    )
