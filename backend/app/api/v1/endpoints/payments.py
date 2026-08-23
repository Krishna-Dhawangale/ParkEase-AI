from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.core.database import get_db
from app.api.deps import get_current_user, ApiResponse
from app.models.user import User
from app.services.payment_service import PaymentService

router = APIRouter()

class CreateOrderRequest(BaseModel):
    booking_id: str

class VerifyPaymentRequest(BaseModel):
    razorpay_payment_id: str
    razorpay_order_id: str
    razorpay_signature: str

@router.post(
    "/create-order",
    summary="Create Razorpay Order",
    response_description="Order details for Razorpay checkout"
)
async def create_order(
    request: CreateOrderRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    service = PaymentService(db)
    order_details = await service.create_razorpay_order(request.booking_id, current_user.id)
    return ApiResponse.ok(data=order_details, message="Order created")

@router.post(
    "/verify",
    summary="Verify Razorpay Payment",
    response_description="Payment verification status"
)
async def verify_payment(
    request: VerifyPaymentRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    service = PaymentService(db)
    result = await service.verify_payment(
        request.razorpay_payment_id,
        request.razorpay_order_id,
        request.razorpay_signature,
        current_user.id
    )
    return ApiResponse.ok(data=result, message="Payment verified successfully")
