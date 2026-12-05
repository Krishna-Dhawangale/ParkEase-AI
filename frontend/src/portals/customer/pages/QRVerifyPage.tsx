import React, { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Check, Car, User, Phone, Mail, MapPin, Clock, Calendar, Shield, Hash, AlertCircle, Loader2, Lock } from 'lucide-react';

interface VerifyData {
  valid?: boolean;
  slot_label?: string;
  start?: string;
  end?: string;
  booking_id?: string;
  status?: string;
  facility?: string;
  slot?: string;
  owner_name?: string;
  owner_phone?: string;
  owner_email?: string;
  vehicle_plate?: string;
  vehicle_model?: string;
  vehicle_color?: string;
  gate_otp?: string;
  start_time?: string;
  end_time?: string;
  total_amount?: number;
  currency?: string;
}

export function QRVerifyPage() {
  const { bookingId } = useParams<{ bookingId: string }>();
  const [data, setData] = useState<VerifyData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!bookingId) return;

    const fetchVerification = async () => {
      try {
        const API_BASE = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/api\/v1\/?$/, '');
        const token = sessionStorage.getItem('parkease-token');
        const headers: Record<string, string> = {};
        if (token) {
          headers['Authorization'] = `Bearer ${token}`;
        }
        const res = await fetch(`${API_BASE}/api/v1/bookings/verify-qr/${bookingId}`, { headers });
        const json = await res.json();

        if (!res.ok) {
          setError(json.detail || 'Booking not found');
          return;
        }

        setData(json.data);
      } catch (err: any) {
        setError('Failed to verify booking');
      } finally {
        setLoading(false);
      }
    };

    fetchVerification();
  }, [bookingId]);

  const formatDateTime = (iso?: string) => {
    if (!iso) return 'N/A';
    const d = new Date(iso);
    return d.toLocaleString('en-IN', {
      day: '2-digit', month: 'short', year: 'numeric',
      hour: '2-digit', minute: '2-digit', hour12: true
    });
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
        <div className="text-center space-y-3">
          <Loader2 className="w-10 h-10 animate-spin text-gray-400 mx-auto" />
          <p className="text-sm text-gray-500">Verifying booking...</p>
        </div>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
        <div className="bg-white rounded-3xl shadow-lg p-8 max-w-sm w-full text-center space-y-4">
          <div className="w-16 h-16 bg-red-100 rounded-full flex items-center justify-center mx-auto">
            <AlertCircle className="w-8 h-8 text-red-600" />
          </div>
          <h2 className="text-xl font-bold text-gray-900">Verification Failed</h2>
          <p className="text-sm text-gray-500">{error || 'Invalid or expired booking QR code.'}</p>
        </div>
      </div>
    );
  }

  const isValid = typeof data.valid === 'boolean'
    ? data.valid
    : (data.status === 'CONFIRMED' || data.status === 'ACTIVE');
  const slotLabel = data.slot_label || data.slot || 'N/A';
  const startIso = data.start || data.start_time;
  const endIso = data.end || data.end_time;
  const hasPrivilegedDetails = Boolean(data.owner_name || data.owner_phone || data.owner_email || data.vehicle_plate);

  return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-3xl shadow-xl max-w-md w-full overflow-hidden">

        {/* Header */}
        <div className={`px-6 py-5 text-white ${
          isValid
            ? 'bg-gradient-to-r from-emerald-500 to-teal-500'
            : 'bg-gradient-to-r from-gray-600 to-gray-700'
        }`}>
          <div className="flex items-center gap-3 mb-2">
            <Shield className="w-6 h-6 opacity-80" />
            <span className="text-xs font-bold uppercase tracking-wider opacity-80">ParkEase AI • Gate Verification</span>
          </div>
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-black">{data.facility || `Slot ${slotLabel}`}</h1>
            <span className={`text-xs font-bold px-3 py-1 rounded-full ${
              isValid ? 'bg-white/20' : 'bg-white/10'
            }`}>
              {data.status || (isValid ? 'VALID' : 'INVALID')}
            </span>
          </div>
        </div>

        <div className="p-6 space-y-5">

          {/* Verification Status */}
          <div className={`rounded-2xl p-4 border text-center ${
            isValid
              ? 'bg-emerald-50 border-emerald-200'
              : 'bg-amber-50 border-amber-200'
          }`}>
            <div className={`w-14 h-14 rounded-full flex items-center justify-center mx-auto mb-2 ${
              isValid ? 'bg-emerald-100' : 'bg-amber-100'
            }`}>
              <Check className={`w-7 h-7 ${isValid ? 'text-emerald-600' : 'text-amber-600'}`} strokeWidth={3} />
            </div>
            <p className={`text-sm font-bold ${isValid ? 'text-emerald-800' : 'text-amber-800'}`}>
              {isValid ? 'Valid Parking Pass' : 'Invalid or Expired Parking Pass'}
            </p>
          </div>

          {/* OTP (only shown to authenticated owner/security) */}
          {data.gate_otp && (
            <div className="text-center">
              <p className="text-[10px] font-bold text-gray-400 uppercase tracking-wider mb-2 flex items-center justify-center gap-1.5">
                <Hash className="w-3 h-3" /> Gate OTP
              </p>
              <div className="flex items-center justify-center gap-2">
                {data.gate_otp.split('').map((digit, i) => (
                  <div key={i} className="w-12 h-14 bg-black text-white rounded-xl flex items-center justify-center text-2xl font-black shadow-md">
                    {digit}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Owner (only for authenticated owner/security) */}
          {(data.owner_name || data.owner_phone || data.owner_email) && (
            <div className="space-y-2">
              <p className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">Owner</p>
              <div className="bg-gray-50 rounded-xl p-3.5 space-y-2 border border-gray-100">
                {data.owner_name && (
                  <div className="flex items-center gap-2.5 text-sm">
                    <User className="w-4 h-4 text-gray-400" />
                    <span className="font-semibold text-gray-900">{data.owner_name}</span>
                  </div>
                )}
                {data.owner_phone && (
                  <div className="flex items-center gap-2.5 text-sm">
                    <Phone className="w-4 h-4 text-gray-400" />
                    <span className="text-gray-700">{data.owner_phone}</span>
                  </div>
                )}
                {data.owner_email && (
                  <div className="flex items-center gap-2.5 text-sm">
                    <Mail className="w-4 h-4 text-gray-400" />
                    <span className="text-gray-700">{data.owner_email}</span>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Vehicle (only for authenticated owner/security) */}
          {data.vehicle_plate && (
            <div className="space-y-2">
              <p className="text-[10px] font-bold text-gray-400 uppercase tracking-wider">Vehicle</p>
              <div className="bg-gray-50 rounded-xl p-3.5 border border-gray-100">
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 bg-black text-white rounded-xl flex items-center justify-center">
                    <Car className="w-5 h-5" />
                  </div>
                  <div>
                    <p className="font-bold text-gray-900 text-sm font-mono tracking-wider">{data.vehicle_plate}</p>
                    <div className="flex items-center gap-2 text-xs text-gray-500 mt-0.5">
                      {data.vehicle_model && <span>{data.vehicle_model}</span>}
                      {data.vehicle_model && data.vehicle_color && <span>•</span>}
                      {data.vehicle_color && (
                        <span className="flex items-center gap-1">
                          <span className="w-2.5 h-2.5 rounded-full border border-gray-300" style={{ backgroundColor: data.vehicle_color.toLowerCase() }}></span>
                          {data.vehicle_color}
                        </span>
                      )}
                    </div>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Booking Details */}
          <div className="space-y-2 text-sm divide-y divide-gray-100">
            <div className="flex justify-between py-2">
              <span className="text-gray-500 flex items-center gap-1.5"><MapPin className="w-3.5 h-3.5" /> Slot</span>
              <span className="font-semibold text-gray-900">{slotLabel}</span>
            </div>
            <div className="flex justify-between py-2">
              <span className="text-gray-500 flex items-center gap-1.5"><Calendar className="w-3.5 h-3.5" /> From</span>
              <span className="font-semibold text-gray-900 text-xs">{formatDateTime(startIso)}</span>
            </div>
            <div className="flex justify-between py-2">
              <span className="text-gray-500 flex items-center gap-1.5"><Clock className="w-3.5 h-3.5" /> Until</span>
              <span className="font-semibold text-gray-900 text-xs">{formatDateTime(endIso)}</span>
            </div>
            {typeof data.total_amount === 'number' && (
              <div className="flex justify-between py-2.5 bg-emerald-50/50 px-3 -mx-0 rounded-xl mt-1">
                <span className="font-bold text-gray-900">Amount</span>
                <span className="font-black text-gray-900">₹{data.total_amount.toFixed(2)}</span>
              </div>
            )}
          </div>

          {!hasPrivilegedDetails && (
            <div className="flex items-center gap-2 text-xs text-gray-500 bg-gray-50 border border-gray-100 rounded-xl p-3">
              <Lock className="w-4 h-4 shrink-0 text-gray-400" />
              <span>Personal driver & vehicle details are hidden for public scans. Sign in as facility owner or security staff to view them.</span>
            </div>
          )}

          {/* Footer */}
          <p className="text-center text-[10px] text-gray-400 pt-2">
            {data.booking_id ? <>Booking ID: {data.booking_id}<br /></> : null}
            Verified by ParkEase AI Gate System
          </p>
        </div>
      </div>
    </div>
  );
}
