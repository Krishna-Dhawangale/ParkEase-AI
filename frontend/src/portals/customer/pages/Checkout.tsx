import React, { useState, useMemo, useEffect, useCallback } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { 
  ChevronLeft, ChevronRight, Car, Plus, Shield, 
  Video, Key, Lightbulb, Check, Navigation, Ticket, ChevronDown, Star,
  Loader2, AlertCircle, MapPin, Clock, Timer, X
} from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { Button } from '../../../components/ui/Button';
import { Card } from '../../../components/ui/Card';
import { QRCodeSVG } from 'qrcode.react';
import { BookingService } from '../../../services/booking.service';
import { PaymentService, ensureRazorpayLoaded } from '../../../services/payment.service';
import { SlotService, type SlotAvailabilityParams } from '../../../services/slot.service';
import { useCountdown } from '../../../hooks/useCountdown';
import { CustomerDigitalTwin } from '../../../components/parking/CustomerDigitalTwin';
import { LiveTwoStageNavigation } from '../../../components/navigation/LiveTwoStageNavigation';
import type { Booking, SlotWithAvailability } from '../../../types/models';
export interface Vehicle {
  id: string;
  plate: string;
  model: string;
  bodyType?: string;
  fuelType?: string;
  color: string;
  type?: string;
  isPrimary: boolean;
  image?: string;
}

// --- Payment Timer Component ---
function PaymentTimer({ expiresAt, onExpire }: { expiresAt: string; onExpire: () => void }) {
  const { formatted, isExpired, totalSeconds } = useCountdown(expiresAt, onExpire);
  if (isExpired) return <span className="text-red-600 font-bold text-sm">Expired</span>;
  return (
    <span className={`font-mono font-bold text-sm ${totalSeconds < 60 ? 'text-red-600 animate-pulse' : 'text-amber-600'}`}>
      <Timer className="w-3.5 h-3.5 inline mr-1" />
      {formatted}
    </span>
  );
}

const ENTRY_TIME_SLOTS = [
  '07:00 AM', '08:00 AM', '09:00 AM', '10:00 AM', '11:00 AM',
  '12:00 PM', '01:00 PM', '02:00 PM', '03:00 PM', '04:00 PM',
  '05:00 PM', '06:00 PM', '07:00 PM', '08:00 PM', '09:00 PM',
];

function parseEntryDateTime(date: Date, timeStr: string): Date | null {
  if (!timeStr) return null;
  const parts = timeStr.split(' ');
  if (parts.length !== 2) return null;
  const [timePart, ampm] = parts;
  const [hourStr, minStr] = timePart.split(':');
  let hour = parseInt(hourStr, 10);
  const minute = parseInt(minStr || '0', 10);
  if (Number.isNaN(hour) || Number.isNaN(minute)) return null;
  if (ampm === 'PM' && hour !== 12) hour += 12;
  if (ampm === 'AM' && hour === 12) hour = 0;

  const dt = new Date(date);
  dt.setHours(hour, minute, 0, 0);
  return dt;
}

function isTimeSlotPast(timeStr: string, date: Date): boolean {
  const now = new Date();
  const isToday = date.toDateString() === now.toDateString();
  if (!isToday) {
    const startOfSelected = new Date(date);
    startOfSelected.setHours(0, 0, 0, 0);
    const startOfToday = new Date(now);
    startOfToday.setHours(0, 0, 0, 0);
    return startOfSelected.getTime() < startOfToday.getTime();
  }
  const slotDt = parseEntryDateTime(date, timeStr);
  if (!slotDt) return true;
  return slotDt.getHours() <= now.getHours();
}

export function Checkout() {
  const navigate = useNavigate();
  const location = useLocation();
  const navState = (location.state as any) || {};

  const facilityId = navState.facilityId || 'f-demo';
  const facilityName = navState.facilityName || 'Empress Mall Parking';
  const basePricePerHour = navState.basePricePerHour || 30;
  const preSelectedSlotId = navState.selectedSlotId || null;

  const [step, setStep] = useState(1);
  const [hasDigitalTwin, setHasDigitalTwin] = useState<boolean | null>(null);
  
  // Date State
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const maxDate = new Date(today);
  maxDate.setDate(today.getDate() + 4);
  
  const [selectedDate, setSelectedDate] = useState<Date>(today);
  const [currentMonth, setCurrentMonth] = useState<Date>(new Date(today.getFullYear(), today.getMonth(), 1));

  const daysInMonth = useMemo(() => {
    const year = currentMonth.getFullYear();
    const month = currentMonth.getMonth();
    const firstDay = new Date(year, month, 1);
    const lastDay = new Date(year, month + 1, 0);
    
    let startDay = firstDay.getDay() - 1;
    if (startDay === -1) startDay = 6;
    
    const days = [];
    
    const prevMonthLastDay = new Date(year, month, 0).getDate();
    for (let i = startDay - 1; i >= 0; i--) {
      const d = new Date(year, month - 1, prevMonthLastDay - i);
      days.push({ date: d, isCurrentMonth: false });
    }
    
    for (let i = 1; i <= lastDay.getDate(); i++) {
      days.push({ date: new Date(year, month, i), isCurrentMonth: true });
    }
    
    const remainingSlots = 42 - days.length;
    for (let i = 1; i <= remainingSlots; i++) {
      days.push({ date: new Date(year, month + 1, i), isCurrentMonth: false });
    }
    
    return days;
  }, [currentMonth]);
  
  const handlePrevMonth = () => {
    setCurrentMonth(new Date(currentMonth.getFullYear(), currentMonth.getMonth() - 1, 1));
  };
  
  const handleNextMonth = () => {
    setCurrentMonth(new Date(currentMonth.getFullYear(), currentMonth.getMonth() + 1, 1));
  };
  
  const [selectedTime, setSelectedTime] = useState<string>('');
  const [durationHours, setDurationHours] = useState(2);

  const availableTimesForSelectedDate = useMemo(
    () => ENTRY_TIME_SLOTS.filter((t) => !isTimeSlotPast(t, selectedDate)),
    [selectedDate]
  );
  const allTimesEndedForDate = availableTimesForSelectedDate.length === 0;
  const hasValidTimeSelected = useMemo(
    () => Boolean(selectedTime && !isTimeSlotPast(selectedTime, selectedDate)),
    [selectedTime, selectedDate]
  );

  // Slots state
  const [slots, setSlots] = useState<SlotWithAvailability[]>([]);
  const [selectedSlotId, setSelectedSlotId] = useState<string | null>(preSelectedSlotId);
  const [loadingSlots, setLoadingSlots] = useState(false);

  // Booking state
  const [createdBooking, setCreatedBooking] = useState<Booking | null>(null);
  const [confirmedBooking, setConfirmedBooking] = useState<Booking | null>(null);
  const [bookingLoading, setBookingLoading] = useState(false);
  const [bookingError, setBookingError] = useState<string | null>(null);
  const [paymentResult, setPaymentResult] = useState<'success' | 'failed' | null>(null);

  // Coupon state
  const [showCouponBox, setShowCouponBox] = useState(false);
  const [couponInput, setCouponInput] = useState('');
  const [appliedCoupon, setAppliedCoupon] = useState<{ code: string; label: string } | null>(null);
  const [couponError, setCouponError] = useState<string | null>(null);

  // --- Vehicles State ---
  const [vehicles, setVehicles] = useState<Vehicle[]>(() => {
    const saved = localStorage.getItem('parkease-vehicles');
    if (saved) {
      try {
        const parsed = JSON.parse(saved);
        if (Array.isArray(parsed) && parsed.length > 0) return parsed;
      } catch (e) {}
    }
    return [];
  });

  const [selectedVehicleId, setSelectedVehicleId] = useState<string>(() => {
    if (vehicles.length > 0) {
      const primary = vehicles.find(v => v.isPrimary);
      return primary ? primary.id : vehicles[0].id;
    }
    return '';
  });

  // Modal State for adding vehicle inside Checkout
  const [isAddVehicleModalOpen, setIsAddVehicleModalOpen] = useState(false);
  const [newPlate, setNewPlate] = useState('');
  const [newModel, setNewModel] = useState('');
  const [newBodyType, setNewBodyType] = useState<'Hatchback' | 'Sedan' | 'SUV' | 'EV' | 'Bike'>('Hatchback');
  const [newFuelType, setNewFuelType] = useState<'Petrol' | 'Diesel' | 'Electric' | 'Hybrid' | 'CNG'>('Petrol');
  const [newColor, setNewColor] = useState('White');

  // Keep selected vehicle in sync
  const selectedVehicle = useMemo(() => {
    return vehicles.find(v => v.id === selectedVehicleId) || vehicles[0] || null;
  }, [vehicles, selectedVehicleId]);

  const handleAddVehicleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newPlate || !newModel) return;

    const created: Vehicle = {
      id: `v-${Date.now()}`,
      plate: newPlate.toUpperCase(),
      model: newModel,
      bodyType: newBodyType,
      fuelType: newFuelType,
      color: newColor,
      isPrimary: vehicles.length === 0,
      image: newFuelType === 'Electric' 
        ? 'https://images.unsplash.com/photo-1563720223185-11003d516935?auto=format&fit=crop&q=80&w=300&h=200' 
        : 'https://images.unsplash.com/photo-1552519507-da3b142c6e3d?auto=format&fit=crop&q=80&w=300&h=200'
    };

    const updated = [...vehicles, created];
    setVehicles(updated);
    localStorage.setItem('parkease-vehicles', JSON.stringify(updated));
    setSelectedVehicleId(created.id);
    setIsAddVehicleModalOpen(false);
    setNewPlate('');
    setNewModel('');
  };

  // Compute start/end time only when a valid entry time is selected
  const computeTimes = useCallback(() => {
    const start = parseEntryDateTime(selectedDate, selectedTime);
    if (!start) return null;

    const end = new Date(start);
    end.setHours(start.getHours() + durationHours);
    return { start, end };
  }, [selectedDate, selectedTime, durationHours]);

  const computedTimes = computeTimes();
  const exitTimeStr = computedTimes
    ? computedTimes.end.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: true })
    : '';

  // Clear invalid/past time or slot when date changes
  useEffect(() => {
    if (selectedTime && isTimeSlotPast(selectedTime, selectedDate)) {
      setSelectedTime('');
      setSelectedSlotId(null);
    }
  }, [selectedDate, selectedTime]);

  useEffect(() => {
    if (!hasValidTimeSelected) {
      setSelectedSlotId(null);
    }
  }, [hasValidTimeSelected]);

  // Fetch available slots when facility/date/time changes
  useEffect(() => {
    if (!facilityId) return;

    const fetchSlots = async () => {
      setLoadingSlots(true);
      try {
        const times = computeTimes();
        const queryStart = times
          ? times.start
          : new Date(selectedDate.getFullYear(), selectedDate.getMonth(), selectedDate.getDate(), 23, 59, 0, 0);
        const queryEnd = times
          ? times.end
          : new Date(queryStart.getTime() + durationHours * 3600 * 1000);

        const params: SlotAvailabilityParams = {
          facility_id: facilityId,
          start_time: queryStart.toISOString(),
          end_time: queryEnd.toISOString(),
        };
        const result = await SlotService.getAvailableSlots(params);
        setSlots(result);

        if (!hasValidTimeSelected) {
          setSelectedSlotId(null);
          return;
        }

        // Clear selected slot if it's no longer available for the new date/time
        setSelectedSlotId(prev => {
          if (prev && !result.find(s => s.id === prev && s.isBookable)) {
            return null;
          }
          return prev;
        });

        // Auto-select pre-selected slot only when valid time is active
        if (preSelectedSlotId) {
          const found = result.find(s => s.id === preSelectedSlotId && s.isBookable);
          if (found) setSelectedSlotId(found.id);
        }
      } catch (err) {
        console.error('Failed to fetch slots:', err);
        setSlots([]);
        setSelectedSlotId(null);
      } finally {
        setLoadingSlots(false);
      }
    };

    fetchSlots();
  }, [facilityId, selectedDate, selectedTime, durationHours, hasValidTimeSelected]);

  // Selected slot info
  const selectedSlot = slots.find(s => s.id === selectedSlotId);
  
  // Find facility pricing if it was configured by client admin
  let facilityPricing = null;
  try {
    const raw = localStorage.getItem('parkease_mock_client_facilities');
    if (raw) {
      const facs = JSON.parse(raw);
      const fac = facs.find((f: any) => f.id === facilityId);
      if (fac && fac.pricing) {
        facilityPricing = fac.pricing;
      }
    }
  } catch (e) {}

  const hourlyRate = Number(
    selectedSlot?.pricePerHour ?? (facilityPricing?.hourlyRate || basePricePerHour || 10)
  );
  const minCharge = facilityPricing?.minimumCharge || 0;
  const maxCharge = facilityPricing?.dailyMaximum || Infinity;
  
  // Calculate based on live slot rate / facility base rate
  let calculatedCharges = hourlyRate * durationHours;
  if (calculatedCharges < minCharge) calculatedCharges = minCharge;
  if (calculatedCharges > maxCharge && durationHours <= 24) calculatedCharges = maxCharge;

  const parkingCharges = Math.ceil(calculatedCharges * 100) / 100;
  const convenienceFee = 0; // Removed manual fee as requested

  const COUPON_RULES: Record<string, { type: 'percent' | 'flat'; value: number; label: string }> = {
    PARK10: { type: 'percent', value: 10, label: '10% off' },
    FIRST20: { type: 'percent', value: 20, label: '20% off' },
    SAVE20: { type: 'percent', value: 20, label: '20% off' },
    WELCOME10: { type: 'flat', value: 10, label: '₹10 off' },
    SAVE50: { type: 'flat', value: 50, label: '₹50 off' },
  };

  const couponDiscount = useMemo(() => {
    if (!appliedCoupon) return 0;
    const rule = COUPON_RULES[appliedCoupon.code];
    if (!rule) return 0;
    const rawDiscount = rule.type === 'percent'
      ? Math.round(parkingCharges * (rule.value / 100) * 100) / 100
      : rule.value;
    const maxAllowed = parkingCharges > 1 ? Math.max(0, Math.round((parkingCharges - 1) * 100) / 100) : parkingCharges;
    return Math.min(rawDiscount, maxAllowed);
  }, [appliedCoupon, parkingCharges]);

  const totalAmount = Math.max(0, Math.round((parkingCharges - couponDiscount + convenienceFee) * 100) / 100);

  const handleApplyCoupon = (rawCode?: string) => {
    const code = (rawCode ?? couponInput).trim().toUpperCase();
    if (!code) {
      setCouponError('Enter a coupon code');
      return;
    }
    const rule = COUPON_RULES[code];
    if (!rule) {
      setCouponError('Invalid code. Try PARK10, FIRST20, WELCOME10, or SAVE50.');
      return;
    }
    setCouponError(null);
    setCouponInput(code);
    setAppliedCoupon({ code, label: rule.label });
  };

  // --- Step 2: Create Booking (PENDING_PAYMENT) ---
  const handleProceedToPayment = async () => {
    if (!hasValidTimeSelected) {
      setBookingError(
        allTimesEndedForDate
          ? 'Booking time for today has ended. Please book for a different date and time.'
          : 'Please select a valid Entry Time before proceeding to payment.'
      );
      return;
    }
    if (!selectedSlotId || !facilityId) return;

    const times = computeTimes();
    if (!times || times.start.getTime() <= Date.now()) {
      setBookingError('Selected entry time has already passed. Please select a different date and time.');
      setSelectedTime('');
      setSelectedSlotId(null);
      return;
    }

    setBookingLoading(true);
    setBookingError(null);

    try {
      const booking = await BookingService.createBooking({
        facility_id: facilityId,
        floor_id: selectedSlot?.floorId || '',
        slot_id: selectedSlotId,
        vehicle_id: selectedVehicle?.id || 'demo-vehicle-id',
        start_time: times.start.toISOString(),
        end_time: times.end.toISOString(),
        coupon_code: appliedCoupon?.code || undefined,
      });
      setCreatedBooking(booking);
      setStep(2);

      // Directly open Razorpay checkout with newly created booking
      await handleConfirmPayment(booking);
    } catch (err: any) {
      setBookingError(err.message || 'Failed to create booking');
    } finally {
      setBookingLoading(false);
    }
  };

  // --- Step 2 → 3: Confirm Payment ---
  const handleConfirmPayment = async (targetBooking?: Booking) => {
    const bookingToPay = targetBooking || createdBooking;
    if (!bookingToPay) return;

    setBookingLoading(true);
    setBookingError(null);
    setPaymentResult(null);

    try {
      // 1. Get Order from Backend
      const order = await PaymentService.createOrder(bookingToPay.id);

      // Ensure Razorpay script is loaded on demand
      await ensureRazorpayLoaded();
      if (typeof (window as any).Razorpay === 'undefined') {
        throw new Error('Razorpay SDK is still loading. Please click Open Payment Window.');
      }

      // 2. Configure Razorpay
      const options = {
        key: order.key,
        amount: order.amount,
        currency: order.currency,
        name: order.name,
        description: order.description,
        order_id: order.order_id,
        handler: async function (response: any) {
          try {
            // 3. Verify Payment
            await PaymentService.verifyPayment({
              razorpay_payment_id: response.razorpay_payment_id,
              razorpay_order_id: response.razorpay_order_id,
              razorpay_signature: response.razorpay_signature
            });
            
            // 4. Fetch the confirmed booking to get the QR code + OTP
            const confirmed = await BookingService.getBooking(bookingToPay.id);
            setConfirmedBooking(confirmed);
            setPaymentResult('success');
            setStep(3);
          } catch (err: any) {
            setBookingError(err.message || 'Payment verification failed');
            setPaymentResult('failed');
            setStep(3);
          } finally {
            setBookingLoading(false);
          }
        },
        modal: {
          ondismiss: function () {
            setBookingLoading(false);
            setBookingError('Payment paused. Your slot is reserved for 2 minutes — click Open Payment Window or pay from My Bookings.');
          }
        },
        theme: {
          color: '#000000'
        }
      };

      // 3. Open Razorpay
      const rzp = new (window as any).Razorpay(options);
      rzp.on('payment.failed', function (response: any) {
        setBookingLoading(false);
        setBookingError(response.error.description || 'Payment failed');
        setPaymentResult('failed');
        setStep(3);
      });
      rzp.open();

    } catch (err: any) {
      setBookingLoading(false);
      setBookingError(err.message || 'Payment initiation failed');
    }
  };

  // Payment TTL expired (2 minutes)
  const handlePaymentExpired = () => {
    setBookingError('Payment failed: 2-minute payment window expired and the slot is free again.');
    setCreatedBooking(null);
    setStep(1);
  };

  const finalBooking = confirmedBooking || createdBooking;

  return (
    <div className="p-8 max-w-7xl mx-auto space-y-8 pb-20">
      {/* Breadcrumbs */}
      <div className="flex items-center text-sm text-gray-500 font-medium">
        <span className="cursor-pointer hover:text-gray-900" onClick={() => navigate('/customer')}>Home</span>
        <span className="mx-2">›</span>
        <span className="cursor-pointer hover:text-gray-900" onClick={() => navigate('/customer/bookings')}>My Bookings</span>
        <span className="mx-2">›</span>
        <span className="text-gray-900">Book Parking</span>
      </div>

      {/* Stepper */}
      <div className="flex items-center justify-between max-w-4xl mx-auto border-b border-gray-100 pb-8 pt-4">
        {[
          { num: 1, label: 'Select Slot & Time' },
          { num: 2, label: 'Payment' },
          { num: 3, label: 'Confirmation' },
          { num: 4, label: 'Navigation' },
        ].map((s, i, arr) => (
          <React.Fragment key={s.num}>
            <div className={`flex items-center gap-3 ${step >= s.num ? '' : 'opacity-50'}`}>
              <div className={`w-8 h-8 rounded-full flex items-center justify-center font-bold text-sm ${step >= s.num ? 'bg-black text-white' : 'border-2 border-gray-300 text-gray-500'}`}>
                {step > s.num ? <Check className="w-4 h-4" /> : s.num}
              </div>
              <span className={`font-bold ${step >= s.num ? 'text-gray-900' : 'text-gray-600'}`}>{s.label}</span>
            </div>
            {i < arr.length - 1 && <div className="flex-1 h-px bg-gray-200 mx-6"></div>}
          </React.Fragment>
        ))}
      </div>

      {/* Error Banner */}
      {bookingError && (
        <div className="bg-red-50 border border-red-200 rounded-xl p-4 flex items-center gap-3">
          <AlertCircle className="w-5 h-5 text-red-500 shrink-0" />
          <p className="text-sm text-red-700 font-medium flex-1">{bookingError}</p>
          <button onClick={() => setBookingError(null)} className="text-red-400 hover:text-red-600">
            <span className="text-xs font-bold">Dismiss</span>
          </button>
        </div>
      )}

      <div className="flex flex-col lg:flex-row gap-8 items-start">
        
        {/* Step 1 — Select Slot & Time */}
        {step === 1 && (
        <div className="flex-[1.5] min-w-0 w-full space-y-6">
          <Card className="p-6">
            <h2 className="text-lg font-bold text-gray-900 mb-6">Select Date & Time</h2>
            
            <div className="flex flex-col md:flex-row gap-8">
              {/* Calendar */}
              <div className="flex-1">
                <p className="text-sm font-medium text-gray-500 mb-4">Date</p>
                <div className="border border-gray-100 rounded-xl p-4">
                  <div className="flex items-center justify-between mb-4">
                    <button type="button" aria-label="Previous month" onClick={handlePrevMonth} className="min-h-[44px] min-w-[44px] sm:min-h-[32px] sm:min-w-[32px] flex items-center justify-center p-1 hover:bg-gray-100 rounded"><ChevronLeft className="w-4 h-4" /></button>
                    <span className="font-bold text-gray-900">
                      {currentMonth.toLocaleString('default', { month: 'long', year: 'numeric' })}
                    </span>
                    <button type="button" aria-label="Next month" onClick={handleNextMonth} className="min-h-[44px] min-w-[44px] sm:min-h-[32px] sm:min-w-[32px] flex items-center justify-center p-1 hover:bg-gray-100 rounded"><ChevronRight className="w-4 h-4" /></button>
                  </div>
                  <div className="grid grid-cols-7 gap-1 text-center text-xs mb-2 text-gray-500 font-medium">
                    <div>Mo</div><div>Tu</div><div>We</div><div>Th</div><div>Fr</div><div>Sa</div><div>Su</div>
                  </div>
                  <div className="grid grid-cols-7 gap-1 text-center text-sm font-medium">
                    {daysInMonth.map((dayObj, i) => {
                      const d = dayObj.date;
                      d.setHours(0, 0, 0, 0);
                      const isPast = d.getTime() < today.getTime();
                      const isTooFar = d.getTime() > maxDate.getTime();
                      const isDisabled = isPast || isTooFar;
                      const isSelected = selectedDate.getTime() === d.getTime();
                      
                      let className = "min-h-[44px] sm:min-h-0 py-2 flex items-center justify-center cursor-pointer rounded-full transition-colors ";
                      if (isSelected) {
                        className += "bg-black text-white font-bold";
                      } else if (isDisabled) {
                        className += "text-gray-300 cursor-not-allowed";
                      } else if (!dayObj.isCurrentMonth) {
                        className += "text-gray-400 hover:bg-gray-100";
                      } else {
                        className += "text-gray-900 hover:bg-gray-100";
                      }
                      
                      return (
                        <div key={i} className={className} onClick={() => {
                          if (isDisabled) return;
                          setSelectedDate(d);
                          setSelectedTime('');
                          setSelectedSlotId(null);
                        }}>
                          {d.getDate()}
                        </div>
                      );
                    })}
                  </div>
                </div>
              </div>

              {/* Time Slots */}
              <div className="flex-[1.2]">
                <p className="text-sm font-medium text-gray-500 mb-4">Entry Time</p>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {ENTRY_TIME_SLOTS.map(time => {
                    const isPast = isTimeSlotPast(time, selectedDate);
                    return (
                      <div 
                        key={time}
                        onClick={() => !isPast && setSelectedTime(time)}
                        className={`border rounded-lg py-2 text-center text-xs font-medium transition-colors ${
                          isPast 
                            ? 'border-gray-100 text-gray-300 bg-gray-50 cursor-not-allowed line-through' 
                            : selectedTime === time 
                            ? 'bg-black border-black text-white cursor-pointer' 
                            : 'border-gray-200 text-gray-700 hover:border-black cursor-pointer'
                        }`}
                      >
                        {time}
                      </div>
                    );
                  })}
                </div>
                {allTimesEndedForDate ? (
                  <div className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2 font-semibold">
                      <AlertCircle className="w-4 h-4 shrink-0 text-red-500" />
                      <span>Booking time for today has ended. Please book for a different date and time.</span>
                    </div>
                    <button
                      type="button"
                      onClick={() => {
                        const tomorrow = new Date(today);
                        tomorrow.setDate(today.getDate() + 1);
                        setSelectedDate(tomorrow);
                        setSelectedTime('');
                        setSelectedSlotId(null);
                      }}
                      className="rounded-lg bg-red-600 px-2.5 py-1 text-[11px] font-bold text-white hover:bg-red-700 transition"
                    >
                      Book for Tomorrow
                    </button>
                  </div>
                ) : !selectedTime ? (
                  <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-2 text-xs font-medium text-amber-800 flex items-center gap-2">
                    <Clock className="w-4 h-4 shrink-0 text-amber-600" />
                    <span>Please select an Entry Time above to view exit time and unlock slots.</span>
                  </div>
                ) : null}
              </div>
            </div>

            {/* Duration */}
            <div className="mt-8">
              <div className="flex items-end justify-between mb-2">
                <p className="text-sm font-medium text-gray-500">Duration</p>
                <select 
                  value={durationHours} 
                  onChange={(e) => setDurationHours(Number(e.target.value))}
                  className="border border-gray-200 rounded-lg px-3 py-1 font-bold text-gray-900 text-sm bg-white cursor-pointer"
                >
                  {[1, 2, 3, 4, 5, 6, 8, 10, 12].map(h => (
                    <option key={h} value={h}>{h} Hour{h > 1 ? 's' : ''}</option>
                  ))}
                </select>
              </div>
              <div className="text-right text-xs text-gray-500 font-medium mt-1">
                {hasValidTimeSelected && exitTimeStr ? (
                  <>Exit by <span className="text-gray-900 font-bold">{exitTimeStr}</span></>
                ) : (
                  <span className="text-amber-600 font-semibold">
                    {allTimesEndedForDate
                      ? 'Today booking time ended — select another date'
                      : 'Select entry time to see exit time'}
                  </span>
                )}
              </div>
            </div>
          </Card>

          {/* Available Slots Grid or Digital Twin */}
          {facilityId && (
            <Card className="p-6">
              <h2 className="text-lg font-bold text-gray-900 mb-4">Available Slots</h2>

              {!hasValidTimeSelected && (
                <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs font-semibold text-amber-800 flex items-center gap-2">
                  <AlertCircle className="w-4 h-4 shrink-0 text-amber-600" />
                  <span>
                    {allTimesEndedForDate
                      ? 'Booking time for today has ended. Please select a different date and time before picking a slot.'
                      : 'Please select an Entry Time above before selecting a parking slot.'}
                  </span>
                </div>
              )}

              <div className={hasDigitalTwin === false ? "hidden" : !hasValidTimeSelected ? "opacity-55 pointer-events-none select-none" : "block"}>
                <CustomerDigitalTwin 
                  facilityId={facilityId} 
                  slots={slots} 
                  selectedSlotId={hasValidTimeSelected ? selectedSlotId : null} 
                  onSlotSelect={(id) => {
                    if (!hasValidTimeSelected) return;
                    setSelectedSlotId(id);
                  }}
                  onHasTwin={setHasDigitalTwin}
                  readOnly={!hasValidTimeSelected}
                />
              </div>

              {hasDigitalTwin === false && (
                <>
                  {loadingSlots ? (
                    <div className="flex items-center justify-center py-8 gap-2">
                      <Loader2 className="w-5 h-5 animate-spin text-gray-400" />
                      <span className="text-sm text-gray-500">Checking availability...</span>
                    </div>
                  ) : slots.length === 0 ? (
                    <div className="text-center py-8">
                      <AlertCircle className="w-8 h-8 text-gray-300 mx-auto mb-2" />
                      <p className="text-sm text-gray-500">No slots found for this facility and time.</p>
                    </div>
                  ) : (
                    <div className="grid grid-cols-4 sm:grid-cols-6 md:grid-cols-8 gap-2">
                      {slots.map((slot) => {
                        const isSelected = selectedSlotId === slot.id;
                        const isMaintenance = slot.status === 'MAINTENANCE';
                        const isUnavailable = !slot.isBookable || isMaintenance;
                        
                        return (
                          <div
                            key={slot.id}
                            onClick={() => hasValidTimeSelected && !isUnavailable && setSelectedSlotId(slot.id)}
                            className={`relative rounded-lg p-2 text-center text-xs font-bold transition-all border ${
                              !hasValidTimeSelected
                                ? 'bg-gray-100 text-gray-400 border-gray-200 cursor-not-allowed opacity-60'
                                : isSelected
                                ? 'bg-black text-white border-black shadow-md scale-105 cursor-pointer'
                                : isMaintenance
                                  ? 'bg-amber-50 text-amber-400 border-amber-200 cursor-not-allowed'
                                  : isUnavailable
                                    ? 'bg-red-50 text-red-300 border-red-100 cursor-not-allowed'
                                    : 'bg-emerald-50 text-emerald-700 border-emerald-200 hover:border-emerald-400 hover:shadow-sm cursor-pointer'
                            }`}
                            title={
                              isMaintenance ? 'Under maintenance' :
                              isUnavailable ? 'Already booked' :
                              `${slot.name} — ₹${slot.pricePerHour || basePricePerHour}/hr`
                            }
                          >
                            {slot.name}
                            {slot.type === 'EV' && <span className="block text-[8px] mt-0.5">⚡ EV</span>}
                            {slot.type === 'ACCESSIBLE' && <span className="block text-[8px] mt-0.5">♿</span>}
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {/* Legend */}
                  <div className="flex items-center gap-4 mt-4 text-[10px] font-medium text-gray-500">
                    <div className="flex items-center gap-1.5">
                      <div className="w-3 h-3 rounded bg-emerald-50 border border-emerald-200"></div> Available
                    </div>
                    <div className="flex items-center gap-1.5">
                      <div className="w-3 h-3 rounded bg-red-50 border border-red-100"></div> Booked
                    </div>
                    <div className="flex items-center gap-1.5">
                      <div className="w-3 h-3 rounded bg-amber-50 border border-amber-200"></div> Maintenance
                    </div>
                    <div className="flex items-center gap-1.5">
                      <div className="w-3 h-3 rounded bg-black"></div> Selected
                    </div>
                  </div>
                </>
              )}
            </Card>
          )}

          {/* Vehicle Selection */}
          <Card className="p-6">
            <h2 className="text-lg font-bold text-gray-900 mb-4">
              Select Vehicle <span className="text-gray-400 font-normal text-sm ml-1">(Optional)</span>
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {vehicles.map((v) => {
                const isSelected = selectedVehicleId ? selectedVehicleId === v.id : v.id === selectedVehicle?.id;
                return (
                  <div
                    key={v.id}
                    onClick={() => setSelectedVehicleId(v.id)}
                    className={`border-2 rounded-xl p-4 flex items-center justify-between cursor-pointer transition-all ${
                      isSelected ? 'border-black bg-gray-50/50' : 'border-gray-200 hover:border-gray-400'
                    }`}
                  >
                    <div className="flex items-center gap-4">
                      <div className="w-10 h-10 bg-gray-100 rounded-full flex items-center justify-center shrink-0">
                        <Car className="w-5 h-5 text-gray-700" />
                      </div>
                      <div>
                        <p className="font-bold text-gray-900 text-sm">{v.plate}</p>
                        <p className="text-[11px] text-gray-500 font-medium">{v.model} • {v.color}</p>
                      </div>
                    </div>
                    <div className={`w-5 h-5 rounded-full border-2 flex items-center justify-center ${
                      isSelected ? 'border-black' : 'border-gray-300'
                    }`}>
                      {isSelected && <div className="w-2.5 h-2.5 rounded-full bg-black"></div>}
                    </div>
                  </div>
                );
              })}

              <div 
                onClick={() => setIsAddVehicleModalOpen(true)}
                className="border border-dashed border-gray-300 rounded-xl p-4 flex items-center justify-center gap-2 cursor-pointer hover:bg-gray-50 transition-colors text-gray-600 font-medium text-sm min-h-[72px]"
              >
                <Plus className="w-4 h-4" /> Add New Vehicle
              </div>
            </div>
          </Card>

          <Card className="p-0 overflow-hidden bg-gray-50/50">
            <div className="flex flex-col md:flex-row items-center divide-y md:divide-y-0 md:divide-x divide-gray-200">
              <div className="p-5 flex items-center gap-4 w-full md:w-auto flex-1">
                <Shield className="w-8 h-8 text-gray-900 shrink-0" strokeWidth={1.5} />
                <div>
                  <h3 className="font-bold text-gray-900 text-sm mb-0.5">Your Safety, Our Priority</h3>
                  <p className="text-[11px] text-gray-500 leading-snug">All our parking facilities are verified and monitored 24x7 for your safety.</p>
                </div>
              </div>
              <div className="p-5 flex items-center justify-around flex-[1.5] w-full bg-white">
                <div className="flex flex-col items-center gap-1.5 text-center">
                  <Video className="w-5 h-5 text-gray-600" strokeWidth={1.5} />
                  <div><p className="font-bold text-[11px] text-gray-900">24x7 CCTV</p><p className="text-[9px] text-gray-500">Surveillance</p></div>
                </div>
                <div className="flex flex-col items-center gap-1.5 text-center">
                  <Key className="w-5 h-5 text-gray-600" strokeWidth={1.5} />
                  <div><p className="font-bold text-[11px] text-gray-900">Secure Entry</p><p className="text-[9px] text-gray-500">Digital Access</p></div>
                </div>
                <div className="flex flex-col items-center gap-1.5 text-center">
                  <Lightbulb className="w-5 h-5 text-gray-600" strokeWidth={1.5} />
                  <div><p className="font-bold text-[11px] text-gray-900">Well Lit</p><p className="text-[9px] text-gray-500">Parking Areas</p></div>
                </div>
              </div>
            </div>
          </Card>
        </div>
        )}

        {/* Step 2 — Payment */}
        {step === 2 && createdBooking && (
        <div className="flex-[1.5] min-w-0 w-full space-y-6">
          {/* Payment TTL warning */}
          {createdBooking.paymentExpiresAt && (
            <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Timer className="w-5 h-5 text-amber-600" />
                <span className="text-sm font-medium text-amber-800">Complete payment before timer expires</span>
              </div>
              <PaymentTimer expiresAt={createdBooking.paymentExpiresAt} onExpire={handlePaymentExpired} />
            </div>
          )}

          <Card className="p-8 text-center flex flex-col items-center justify-center min-h-[300px]">
            <div className="w-16 h-16 bg-blue-50 rounded-full flex items-center justify-center mb-6">
              <Shield className="w-8 h-8 text-blue-600" />
            </div>
            <h2 className="text-xl font-bold text-gray-900 mb-2">Secure Payment Gateway</h2>
            <p className="text-sm text-gray-500 max-w-md mx-auto mb-8">
              Razorpay securely handles all payment methods including UPI, Credit/Debit Cards, and Netbanking.
            </p>
            <Button 
              id="razorpay-trigger-btn"
              variant="primary" 
              className="h-12 px-8 text-base shadow-sm"
              onClick={() => handleConfirmPayment()}
              disabled={bookingLoading}
            >
              {bookingLoading ? (
                <><Loader2 className="w-4 h-4 animate-spin mr-2" /> Initializing...</>
              ) : (
                'Open Payment Window'
              )}
            </Button>
          </Card>
        </div>
        )}
        
        {/* Step 3 — Payment Result Popup */}
        {step === 3 && (
        <div className="flex-[1.5] space-y-6">
          {/* Full-screen overlay popup */}
          <AnimatePresence>
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="fixed inset-0 z-50 flex items-center justify-center p-0 sm:p-4 bg-black/60 backdrop-blur-sm"
            >
              <motion.div
                initial={{ scale: 0.8, opacity: 0, y: 30 }}
                animate={{ scale: 1, opacity: 1, y: 0 }}
                transition={{ type: 'spring', duration: 0.6, bounce: 0.3 }}
                className="relative w-full max-w-lg min-h-dvh sm:min-h-0 sm:max-h-[90dvh] overflow-y-auto bg-white rounded-none sm:rounded-3xl shadow-2xl safe-bottom"
              >
                {paymentResult === 'success' && confirmedBooking ? (
                  /* ─── SUCCESS STATE ─── */
                  <div className="p-8 text-center">
                    {/* Animated checkmark */}
                    <motion.div
                      initial={{ scale: 0 }}
                      animate={{ scale: 1 }}
                      transition={{ type: 'spring', delay: 0.2, duration: 0.5 }}
                      className="w-24 h-24 bg-emerald-100 rounded-full flex items-center justify-center mx-auto mb-6"
                    >
                      <motion.div
                        initial={{ scale: 0 }}
                        animate={{ scale: 1 }}
                        transition={{ delay: 0.5, type: 'spring' }}
                      >
                        <Check className="w-12 h-12 text-emerald-600" strokeWidth={3} />
                      </motion.div>
                    </motion.div>

                    <motion.h2
                      initial={{ opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: 0.4 }}
                      className="text-2xl font-black text-gray-900 mb-2"
                    >
                      Booking Confirmed!
                    </motion.h2>
                    <motion.p
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      transition={{ delay: 0.5 }}
                      className="text-gray-500 mb-6 text-sm"
                    >
                      Your spot <strong>{confirmedBooking.slotName}</strong> at <strong>{confirmedBooking.facilityName}</strong> is reserved.
                    </motion.p>

                    {/* Mini Ticket Preview */}
                    <motion.div
                      initial={{ opacity: 0, y: 15 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: 0.6 }}
                      className="bg-gray-50 rounded-2xl p-5 border border-gray-200 mb-6 text-left"
                    >
                      <div className="flex items-start gap-4">
                        {/* QR Code — readable text */}
                        <div className="bg-white p-2 rounded-xl border border-gray-200 shadow-sm shrink-0">
                          <QRCodeSVG
                            value={[
                              `PARKEASE GATE PASS`,
                              `Owner: ${confirmedBooking.ownerName || 'N/A'}`,
                              `Vehicle: ${confirmedBooking.vehiclePlate}`,
                              confirmedBooking.vehicleModel ? `Model: ${confirmedBooking.vehicleModel}${confirmedBooking.vehicleColor ? ' | ' + confirmedBooking.vehicleColor : ''}` : '',
                              `Slot: ${confirmedBooking.slotName || 'N/A'}`,
                              confirmedBooking.gateOtp ? `OTP: ${confirmedBooking.gateOtp}` : '',
                              `ID: ${confirmedBooking.id}`,
                            ].filter(Boolean).join('\n')}
                            size={90}
                            level="M"
                          />
                        </div>
                        <div className="flex-1 min-w-0 space-y-1.5">
                          <p className="text-[10px] font-mono font-bold text-gray-400 uppercase">{confirmedBooking.id}</p>
                          <p className="font-bold text-gray-900 text-sm truncate">{confirmedBooking.facilityName}</p>
                          <div className="flex items-center gap-2 text-xs text-gray-500">
                            <MapPin className="w-3 h-3" />
                            <span>{confirmedBooking.floorName} • {confirmedBooking.slotName}</span>
                          </div>
                          <div className="flex items-center gap-2 text-xs text-gray-500">
                            <Car className="w-3 h-3" />
                            <span>{confirmedBooking.vehiclePlate}</span>
                            {confirmedBooking.vehicleModel && (
                              <span className="text-gray-400">• {confirmedBooking.vehicleModel}</span>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* OTP Display */}
                      {confirmedBooking.gateOtp && (
                        <div className="mt-4 pt-3 border-t border-gray-200">
                          <p className="text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-1">Gate Verification OTP</p>
                          <div className="flex items-center gap-2">
                            {confirmedBooking.gateOtp.split('').map((digit, i) => (
                              <div key={i} className="w-10 h-12 bg-black text-white rounded-xl flex items-center justify-center text-xl font-black">
                                {digit}
                              </div>
                            ))}
                            <div className="ml-2 text-[10px] text-gray-400 leading-tight">
                              Share this OTP<br/>at parking gate
                            </div>
                          </div>
                        </div>
                      )}
                    </motion.div>

                    {/* Action Buttons */}
                    <div className="flex flex-wrap gap-2.5">
                      {hasDigitalTwin !== false && (
                        <Button
                          variant="primary"
                          className="flex-1 h-12 text-sm font-bold shadow-lg"
                          onClick={() => setStep(4)}
                        >
                          <Navigation className="w-4 h-4 mr-2" />
                          View 3D Twin Route
                        </Button>
                      )}
                      <Button
                        variant={hasDigitalTwin !== false ? 'outline' : 'primary'}
                        className="flex-1 h-12 text-sm font-bold"
                        onClick={() => navigate('/customer/bookings', { state: { selectBookingId: confirmedBooking.id } })}
                      >
                        <Ticket className="w-4 h-4 mr-2" />
                        View Full Ticket
                      </Button>
                      <Button
                        variant="outline"
                        className="h-12 px-5"
                        onClick={() => navigate('/customer/search')}
                      >
                        Done
                      </Button>
                    </div>
                  </div>
                ) : (
                  /* ─── FAILED STATE ─── */
                  <div className="p-8 text-center">
                    <motion.div
                      initial={{ scale: 0 }}
                      animate={{ scale: 1 }}
                      transition={{ type: 'spring', delay: 0.2 }}
                      className="w-24 h-24 bg-red-100 rounded-full flex items-center justify-center mx-auto mb-6"
                    >
                      <X className="w-12 h-12 text-red-600" strokeWidth={3} />
                    </motion.div>

                    <h2 className="text-2xl font-black text-gray-900 mb-2">Payment Failed</h2>
                    <p className="text-gray-500 mb-2 text-sm">
                      {bookingError || 'Something went wrong with your payment.'}
                    </p>
                    <p className="text-xs text-gray-400 mb-6">Your slot reservation is still held. Please try again.</p>

                    <div className="flex gap-3">
                      <Button
                        variant="primary"
                        className="flex-1 h-12 text-sm font-bold"
                        onClick={() => {
                          setPaymentResult(null);
                          setBookingError(null);
                          setStep(2);
                        }}
                      >
                        Try Again
                      </Button>
                      <Button
                        variant="outline"
                        className="h-12 px-5"
                        onClick={() => navigate('/customer/search')}
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}
              </motion.div>
            </motion.div>
          </AnimatePresence>
        </div>
        )}
        
        {/* Step 4 — 2-Stage Live Navigation (User GPS → Facility Gate → Indoor 3D Spot) */}
        {step === 4 && confirmedBooking && (
        <div className="flex-1 w-full space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-xl font-bold text-gray-900">
                Live Two-Stage Navigation to Spot {confirmedBooking.slotName}
              </h2>
              <p className="text-sm text-gray-500">
                {confirmedBooking.facilityName} · Stage 1: GPS Route to Gate → Stage 2: Indoor 3D Bay Route
              </p>
            </div>
            <div className="flex items-center gap-2.5">
              <Button variant="primary" onClick={() => navigate('/customer/bookings', { state: { selectBookingId: confirmedBooking.id } })}>
                <Ticket className="w-4 h-4 mr-2" />
                View Full Ticket
              </Button>
              <Button variant="outline" onClick={() => navigate('/customer/search')}>
                Done
              </Button>
            </div>
          </div>

          <LiveTwoStageNavigation
            facilityId={facilityId}
            facilityName={confirmedBooking.facilityName || facilityName}
            slotId={confirmedBooking.slotId || selectedSlotId}
            slotName={confirmedBooking.slotName}
            floorName={confirmedBooking.floorName}
            bookingId={confirmedBooking.id}
            slots={slots}
            onHasTwin={setHasDigitalTwin}
            defaultStage="outdoor"
          />
        </div>
        )}

        {/* Right Column — Booking Summary (Steps 1 & 2) */}
        {step < 3 && (
        <div className="flex-1 min-w-0 w-full space-y-4 lg:sticky lg:top-8 lg:self-start">
          <Card className="p-6">
            <h2 className="text-lg font-bold text-gray-900 mb-6">Booking Summary</h2>
            
            <div className="flex gap-4 mb-6 pb-6 border-b border-gray-100">
              <div>
                <h3 className="font-bold text-gray-900 text-[15px] mb-1 leading-tight">{facilityName}</h3>
                {selectedSlot && (
                  <p className="text-[11px] text-gray-500 mb-2">
                    {selectedSlot.floorName && `${selectedSlot.floorName} • `}Slot {selectedSlot.name}
                  </p>
                )}
              </div>
            </div>

            <div className="space-y-4 mb-6 pb-6 border-b border-gray-100">
              <div className="flex justify-between items-center text-sm">
                <span className="text-gray-500 font-medium">Date</span>
                <span className="text-gray-900 font-bold">
                  {selectedDate.toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })}
                </span>
              </div>
              <div className="flex justify-between items-center text-sm">
                <span className="text-gray-500 font-medium">Entry Time</span>
                <span className={`font-bold ${hasValidTimeSelected ? 'text-gray-900' : 'text-amber-600'}`}>
                  {hasValidTimeSelected ? selectedTime : 'Not selected'}
                </span>
              </div>
              <div className="flex justify-between items-center text-sm">
                <span className="text-gray-500 font-medium">Duration</span>
                <span className="text-gray-900 font-bold">{durationHours} Hour{durationHours > 1 ? 's' : ''}</span>
              </div>
              <div className="flex justify-between items-center text-sm">
                <span className="text-gray-500 font-medium">Slot</span>
                <span className="text-gray-900 font-bold">{selectedSlot?.name || 'Not selected'}</span>
              </div>
              <div className="flex justify-between items-center text-sm">
                <span className="text-gray-500 font-medium">Vehicle</span>
                <span className="text-gray-900 font-bold">{selectedVehicle ? selectedVehicle.plate : 'Not selected'}</span>
              </div>
            </div>

            <div className="space-y-3 mb-6 pb-6 border-b border-gray-100">
              <div className="flex justify-between items-center text-sm">
                <span className="text-gray-500 font-medium">Parking Charges</span>
                <span className="text-gray-900 font-bold">₹{parkingCharges.toFixed(2)}</span>
              </div>
              {appliedCoupon && couponDiscount > 0 && (
                <div className="flex justify-between items-center text-sm text-emerald-600">
                  <span className="font-medium">Coupon ({appliedCoupon.code})</span>
                  <span className="font-bold">-₹{couponDiscount.toFixed(2)}</span>
                </div>
              )}
              <div className="flex justify-between items-center text-sm">
                <span className="text-gray-500 font-medium">Convenience Fee</span>
                <span className="text-gray-900 font-bold">₹{convenienceFee.toFixed(2)}</span>
              </div>
            </div>

            <div className="flex justify-between items-center mb-6">
              <span className="text-gray-900 font-bold text-lg">Total Amount</span>
              <span className="text-gray-900 font-bold text-2xl">₹{totalAmount.toFixed(2)}</span>
            </div>

            <div className="space-y-3">
              {step === 1 ? (
                <>
                  <Button 
                    variant="primary" 
                    className="w-full h-12 text-base shadow-sm" 
                    onClick={handleProceedToPayment}
                    disabled={!hasValidTimeSelected || !selectedSlotId || bookingLoading || !facilityId}
                  >
                    {bookingLoading ? (
                      <><Loader2 className="w-4 h-4 animate-spin mr-2" /> Creating Booking...</>
                    ) : !hasValidTimeSelected ? (
                      allTimesEndedForDate ? 'Book for Another Date & Time' : 'Select Entry Time First'
                    ) : (
                      'Proceed to Payment'
                    )}
                  </Button>
                  {!hasValidTimeSelected && (
                    <p className="text-[11px] font-medium text-center text-amber-700">
                      {allTimesEndedForDate
                        ? 'Today booking time has ended. Please pick another date & time.'
                        : 'Select a valid entry time before picking a slot and paying.'}
                    </p>
                  )}
                </>
              ) : (
                <Button 
                  variant="primary" 
                  className="w-full h-12 text-base shadow-sm" 
                  onClick={() => {
                    const payBtn = document.getElementById('razorpay-trigger-btn');
                    if (payBtn) payBtn.click();
                  }}
                  disabled={bookingLoading}
                >
                  {bookingLoading ? (
                    <><Loader2 className="w-4 h-4 animate-spin mr-2" /> Processing...</>
                  ) : (
                    'Proceed to Pay'
                  )}
                </Button>
              )}
              {step === 1 && (
                <>
                  <Button
                    type="button"
                    variant="outline"
                    className="w-full h-12 bg-white"
                    onClick={() => setShowCouponBox((prev) => !prev)}
                  >
                    <Ticket className="w-4 h-4 mr-2 text-gray-600" />
                    {appliedCoupon ? `Coupon Applied: ${appliedCoupon.code} (-₹${couponDiscount.toFixed(0)})` : 'Apply Coupon'}
                  </Button>

                  {showCouponBox && (
                    <div className="rounded-xl border border-gray-200 bg-gray-50 p-3 space-y-2.5">
                      <div className="flex gap-2">
                        <input
                          type="text"
                          value={couponInput}
                          onChange={(e) => setCouponInput(e.target.value.toUpperCase())}
                          placeholder="Enter code (e.g. PARK10)"
                          className="flex-1 rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-xs font-bold uppercase text-gray-900 outline-none focus:border-black"
                        />
                        {appliedCoupon ? (
                          <button
                            type="button"
                            onClick={() => {
                              setAppliedCoupon(null);
                              setCouponInput('');
                              setCouponError(null);
                            }}
                            className="rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs font-bold text-red-600 hover:bg-red-100"
                          >
                            Remove
                          </button>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleApplyCoupon()}
                            className="rounded-lg bg-black px-3 py-1.5 text-xs font-bold text-white hover:bg-gray-800"
                          >
                            Apply
                          </button>
                        )}
                      </div>
                      {couponError && (
                        <p className="text-[11px] font-medium text-red-600">{couponError}</p>
                      )}
                      <div className="flex flex-wrap gap-1.5">
                        {(['PARK10', 'FIRST20', 'WELCOME10'] as const).map((code) => (
                          <button
                            key={code}
                            type="button"
                            onClick={() => handleApplyCoupon(code)}
                            className={`rounded-md border px-2 py-0.5 text-[10px] font-bold transition ${
                              appliedCoupon?.code === code
                                ? 'border-emerald-600 bg-emerald-600 text-white'
                                : 'border-gray-200 bg-white text-gray-700 hover:border-black'
                            }`}
                          >
                            {code} ({COUPON_RULES[code].label})
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </Card>

          <Card className="p-0 overflow-hidden divide-y divide-gray-100">
            <div className="p-4 flex gap-3">
              <div className="w-8 h-8 rounded-full border border-gray-200 flex items-center justify-center shrink-0">
                <Shield className="w-4 h-4 text-gray-600" strokeWidth={1.5} />
              </div>
              <div>
                <p className="font-bold text-[13px] text-gray-900">Free cancellation</p>
                <p className="text-[11px] text-gray-500">Up to 30 mins before entry</p>
              </div>
            </div>
            <div className="p-4 flex gap-3">
              <div className="w-8 h-8 rounded-full border border-gray-200 flex items-center justify-center shrink-0">
                <Shield className="w-4 h-4 text-gray-600" strokeWidth={1.5} />
              </div>
              <div>
                <p className="font-bold text-[13px] text-gray-900">Safe & Secure</p>
                <p className="text-[11px] text-gray-500">24x7 CCTV & Security</p>
              </div>
            </div>
            <div className="p-4 flex gap-3">
              <div className="w-8 h-8 rounded-full border border-gray-200 flex items-center justify-center shrink-0">
                <Check className="w-4 h-4 text-gray-600" strokeWidth={1.5} />
              </div>
              <div>
                <p className="font-bold text-[13px] text-gray-900">Instant Confirmation</p>
                <p className="text-[11px] text-gray-500">Get booking in seconds</p>
              </div>
            </div>
          </Card>
        </div>
        )}
      </div>

      {/* Add Vehicle Modal */}
      <AnimatePresence>
        {isAddVehicleModalOpen && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-0 sm:p-4">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              onClick={() => setIsAddVehicleModalOpen(false)}
              className="fixed inset-0 bg-black/50 backdrop-blur-sm"
            />

            <motion.div
              initial={{ scale: 0.95, opacity: 0, y: 10 }}
              animate={{ scale: 1, opacity: 1, y: 0 }}
              exit={{ scale: 0.95, opacity: 0, y: 10 }}
              className="relative w-full max-w-lg min-h-dvh sm:min-h-0 sm:max-h-[90dvh] overflow-y-auto bg-white rounded-none sm:rounded-3xl p-5 sm:p-6 md:p-8 shadow-2xl z-10 border-0 sm:border border-gray-100 safe-bottom"
            >
              <button
                type="button"
                aria-label="Close add vehicle modal"
                onClick={() => setIsAddVehicleModalOpen(false)}
                className="absolute top-4 right-4 sm:top-6 sm:right-6 min-h-[44px] min-w-[44px] flex items-center justify-center p-2 rounded-full hover:bg-gray-100 text-gray-400 hover:text-gray-700 transition-colors"
              >
                <X className="w-5 h-5" />
              </button>

              <form onSubmit={handleAddVehicleSubmit} className="space-y-4">
                <div className="flex items-center gap-3 mb-2">
                  <div className="w-10 h-10 rounded-2xl bg-black text-white flex items-center justify-center">
                    <Car className="w-5 h-5" />
                  </div>
                  <div>
                    <h3 className="text-xl font-bold text-gray-900">Add New Vehicle</h3>
                    <p className="text-xs text-gray-500">Register license plate and vehicle details</p>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-700 mb-1">License Plate Number</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. MH 40 GD 3868"
                    value={newPlate}
                    onChange={(e) => setNewPlate(e.target.value)}
                    className="w-full bg-gray-50 border border-gray-200 rounded-xl px-4 py-2.5 text-sm uppercase font-mono tracking-wider focus:outline-none focus:ring-2 focus:ring-black/5 focus:border-black"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-700 mb-1">Vehicle Model & Make</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. Maruti Suzuki Desire"
                    value={newModel}
                    onChange={(e) => setNewModel(e.target.value)}
                    className="w-full bg-gray-50 border border-gray-200 rounded-xl px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-black/5 focus:border-black"
                  />
                </div>

                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-xs font-semibold text-gray-700 mb-1">Body Type</label>
                    <select
                      value={newBodyType}
                      onChange={(e) => setNewBodyType(e.target.value as any)}
                      className="w-full bg-gray-50 border border-gray-200 rounded-xl px-3 py-2.5 text-xs font-semibold text-gray-800 focus:outline-none focus:ring-2 focus:ring-black/5 focus:border-black"
                    >
                      <option value="Hatchback">Hatchback</option>
                      <option value="Sedan">Sedan</option>
                      <option value="SUV">SUV</option>
                      <option value="EV">Electric / EV</option>
                      <option value="Bike">Two Wheeler</option>
                    </select>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-gray-700 mb-1">Fuel Type</label>
                    <select
                      value={newFuelType}
                      onChange={(e) => setNewFuelType(e.target.value as any)}
                      className="w-full bg-gray-50 border border-gray-200 rounded-xl px-3 py-2.5 text-xs font-semibold text-gray-800 focus:outline-none focus:ring-2 focus:ring-black/5 focus:border-black"
                    >
                      <option value="Petrol">Petrol</option>
                      <option value="Diesel">Diesel</option>
                      <option value="Electric">Electric</option>
                      <option value="Hybrid">Hybrid</option>
                      <option value="CNG">CNG</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-700 mb-1">Color</label>
                  <input
                    type="text"
                    placeholder="e.g. White"
                    value={newColor}
                    onChange={(e) => setNewColor(e.target.value)}
                    className="w-full bg-gray-50 border border-gray-200 rounded-xl px-3.5 py-2.5 text-xs focus:outline-none focus:ring-2 focus:ring-black/5 focus:border-black"
                  />
                </div>

                <button
                  type="submit"
                  className="w-full bg-black text-white font-semibold py-3 rounded-xl text-sm hover:bg-gray-800 transition-colors shadow-md mt-4"
                >
                  Save & Select Vehicle
                </button>
              </form>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}
