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

let razorpayLoadPromise: Promise<void> | null = null;

export function ensureRazorpayLoaded(): Promise<void> {
  if (typeof (window as any).Razorpay !== 'undefined') {
    return Promise.resolve();
  }
  if (razorpayLoadPromise) return razorpayLoadPromise;
  razorpayLoadPromise = new Promise<void>((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://checkout.razorpay.com/v1/checkout.js';
    script.async = true;
    script.onload = () => resolve();
    script.onerror = () => {
      razorpayLoadPromise = null;
      reject(new Error('Razorpay payment window failed to load. Please retry.'));
    };
    document.body.appendChild(script);
  });
  return razorpayLoadPromise;
}

export const PaymentService = {
  createOrder: async (bookingId: string): Promise<RazorpayOrderResponse> => {
    return ApiClient.post<RazorpayOrderResponse>('/payments/create-order', { booking_id: bookingId });
  },

  verifyPayment: async (data: VerifyPaymentRequest): Promise<{ status: string, booking_id: string }> => {
    return ApiClient.post<{ status: string, booking_id: string }>('/payments/verify', data);
  },

  createOverstayOrder: async (bookingId: string): Promise<RazorpayOrderResponse> => {
    return ApiClient.post<RazorpayOrderResponse>('/payments/overstay/create-order', { booking_id: bookingId });
  },

  verifyOverstayPayment: async (data: VerifyPaymentRequest): Promise<{ status: string, booking_id: string, overstay_paid_amount?: number, payment_due?: boolean }> => {
    return ApiClient.post('/payments/overstay/verify', data);
  },
};
