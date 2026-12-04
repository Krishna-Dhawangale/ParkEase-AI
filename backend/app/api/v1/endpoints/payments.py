from typing import Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.core.database import get_db
from app.core.security import SlidingWindowRateLimiter
from app.api.deps import get_current_user, ApiResponse
from app.models.user import User
from app.services.payment_service import PaymentService

router = APIRouter()
payment_ip_limiter = SlidingWindowRateLimiter(
    max_requests=settings.PAYMENT_RATE_LIMIT_MAX_REQUESTS,
    window_seconds=60,
)


def _check_payment_rate(request: Request, scope: str) -> None:
    ip = request.client.host if request.client else "unknown"
    if not payment_ip_limiter.check_and_record(f"{scope}:{ip}"):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many payment requests. Please wait a moment.",
        )


class CreateOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    booking_id: str = Field(..., min_length=1, max_length=128)


class VerifyPaymentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    razorpay_payment_id: str = Field(..., min_length=4, max_length=128)
    razorpay_order_id: str = Field(..., min_length=4, max_length=128)
    razorpay_signature: str = Field(..., min_length=4, max_length=256)


@router.post(
    "/create-order",
    summary="Create Razorpay Order",
    response_description="Order details for Razorpay checkout"
)
async def create_order(
    payload: CreateOrderRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    _check_payment_rate(request, "order")
    service = PaymentService(db)
    order_details = await service.create_razorpay_order(payload.booking_id, current_user.id)
    return ApiResponse.ok(data=order_details, message="Order created")

@router.post(
    "/verify",
    summary="Verify Razorpay Payment",
    response_description="Payment verification status"
)
async def verify_payment(
    payload: VerifyPaymentRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    _check_payment_rate(request, "verify")
    service = PaymentService(db)
    result = await service.verify_payment(
        payload.razorpay_payment_id,
        payload.razorpay_order_id,
        payload.razorpay_signature,
        current_user.id
    )
    return ApiResponse.ok(data=result, message="Payment verified successfully")


@router.post(
    "/overstay/create-order",
    summary="Create Razorpay Order for Overstay Extra Charges",
    response_description="Order details for Razorpay overstay fee checkout",
)
async def create_overstay_order(
    payload: CreateOrderRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _check_payment_rate(request, "ovr_order")
    service = PaymentService(db)
    order_details = await service.create_overstay_razorpay_order(payload.booking_id, current_user.id)
    return ApiResponse.ok(data=order_details, message="Overstay order created")


@router.post(
    "/overstay/verify",
    summary="Verify Razorpay Overstay Payment",
    response_description="Overstay fee verification status",
)
async def verify_overstay_payment(
    payload: VerifyPaymentRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    _check_payment_rate(request, "ovr_verify")
    service = PaymentService(db)
    result = await service.verify_overstay_payment(
        payload.razorpay_payment_id,
        payload.razorpay_order_id,
        payload.razorpay_signature,
        current_user.id,
    )
    return ApiResponse.ok(data=result, message="Overstay charges settled. Enter Exit OTP at gate.")


@router.post(
    "/webhook",
    summary="Razorpay Server-to-Server Payment Webhook",
    response_description="Webhook processing status",
)
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(default=None, alias="X-Razorpay-Signature"),
    db: AsyncSession = Depends(get_db),
):
    raw_body = await request.body()
    service = PaymentService(db)
    result = await service.handle_razorpay_webhook(raw_body, x_razorpay_signature)
    return ApiResponse.ok(data=result, message="Webhook handled")
