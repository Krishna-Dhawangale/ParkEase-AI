import { ApiClient } from '../lib/api-client';

export interface RazorpayOrderResponse {
  order_id: string;
  amount: number;
  currency: string;
  key: string;
  name: string;
  description: string;
  booking_id: string;
}

export interface VerifyPaymentRequest {
  razorpay_payment_id: string;
  razorpay_order_id: string;
  razorpay_signature: string;
}

export const PaymentService = {
  createOrder: async (bookingId: string): Promise<RazorpayOrderResponse> => {
    return ApiClient.post<RazorpayOrderResponse>('/payments/create-order', { booking_id: bookingId });
  },

  verifyPayment: async (data: VerifyPaymentRequest): Promise<{ status: string, booking_id: string }> => {
    return ApiClient.post<{ status: string, booking_id: string }>('/payments/verify', data);
  }
};
