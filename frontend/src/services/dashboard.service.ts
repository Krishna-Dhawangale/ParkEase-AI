import { type KPICard, type PeakHourDataPoint, type RecentBooking, type RevenueDataPoint, type BookingStatus } from '../portals/client-admin/dashboard/data';
import { ApiClient } from '../lib/api-client';
import { FacilityService } from '../portals/client-admin/parking/facility.service';

const toDashboardStatus = (status: string): BookingStatus => {
  if (status === 'ACTIVE' || status === 'CONFIRMED' || status === 'OVERSTAYING') return 'Active';
  if (status === 'CANCELLED') return 'Cancelled';
  if (status === 'PENDING_PAYMENT') return 'Pending';
  return 'Completed';
};

const fetchTenantBookingsRaw = async (limit: number = 200): Promise<any[]> => {
  try {
    const res = await ApiClient.get<any>(`/bookings/tenant?limit=${limit}`);
    return Array.isArray(res) ? res : (res?.data ?? []);
  } catch {
    return [];
  }
};

const isPaidBooking = (b: any): boolean => {
  const s = String(b?.status || '').toUpperCase();
  return s === 'CONFIRMED' || s === 'ACTIVE' || s === 'COMPLETED' || s === 'OVERSTAYING';
};

export const DashboardService = {
  getKPIs: async (tenantId: string): Promise<KPICard[]> => {
    const [bookings, facilities] = await Promise.all([
      fetchTenantBookingsRaw(500),
      FacilityService.getByTenant(tenantId).catch(() => []),
    ]);

    const todayStr = new Date().toDateString();
    const todayBookings = bookings.filter((b) => b.created_at && new Date(b.created_at).toDateString() === todayStr);
    const todayRevenue = todayBookings.filter(isPaidBooking).reduce((s, b) => s + Number(b.total_amount || 0), 0);
    const activeNow = bookings.filter((b) => {
      const s = String(b.status || '').toUpperCase();
      return s === 'CONFIRMED' || s === 'ACTIVE' || s === 'OVERSTAYING';
    }).length;
    const vehiclesInside = bookings.filter((b) => {
      const s = String(b.status || '').toUpperCase();
      return s === 'ACTIVE' || s === 'OVERSTAYING';
    }).length;
    const totalCap = facilities.reduce((s, f) => s + Number(f.totalCapacity || 0), 0);
    const availableCap = Math.max(0, totalCap - activeNow);

    return [
      {
        id: 'today-revenue',
        title: "Today's Revenue",
        value: `₹${Math.round(todayRevenue).toLocaleString('en-IN')}`,
        change: 0,
        trend: 'up',
        icon: 'IndianRupee',
        sparkline: [],
        color: 'blue',
      },
      {
        id: 'total-bookings',
        title: 'Bookings Today',
        value: String(todayBookings.length),
        change: activeNow,
        trend: 'up',
        icon: 'CalendarCheck',
        sparkline: [],
        color: 'emerald',
      },
      {
        id: 'occupied',
        title: 'Vehicles Inside',
        value: String(vehiclesInside),
        change: activeNow,
        trend: 'up',
        icon: 'Car',
        sparkline: [],
        color: 'amber',
      },
      {
        id: 'available',
        title: 'Available Spaces',
        value: String(availableCap),
        change: totalCap,
        trend: 'up',
        icon: 'Map',
        sparkline: [],
        color: 'indigo',
      },
    ];
  },

  getRevenueData: async (_tenantId: string): Promise<RevenueDataPoint[]> => {
    const bookings = await fetchTenantBookingsRaw(500);
    const byDay = new Map<string, number>();
    for (const b of bookings) {
      if (!isPaidBooking(b) || !b.created_at) continue;
      const label = new Date(b.created_at).toLocaleDateString('en-IN', { day: '2-digit', month: 'short' });
      byDay.set(label, (byDay.get(label) || 0) + Number(b.total_amount || 0));
    }
    return Array.from(byDay.entries()).reverse().map(([month, revenue]) => ({
      month,
      revenue: Math.round(revenue),
      expenses: 0,
      profit: Math.round(revenue),
    }));
  },

  getOccupancyData: async (_tenantId: string) => {
    return [];
  },

  getPeakHourData: async (_tenantId: string): Promise<PeakHourDataPoint[]> => {
    const bookings = await fetchTenantBookingsRaw(500);
    const byHour = new Map<number, number>();
    for (const b of bookings) {
      if (!b.start_time) continue;
      const h = new Date(b.start_time).getHours();
      byHour.set(h, (byHour.get(h) || 0) + 1);
    }
    return Array.from(byHour.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([h, count]) => ({
        hour: `${String(h).padStart(2, '0')}:00`,
        occupancy: count,
        entries: count,
        exits: 0,
      }));
  },

  getRecentBookings: async (_tenantId: string): Promise<RecentBooking[]> => {
    const rows = await fetchTenantBookingsRaw(5);
    return rows.map((b: any) => ({
      id: b.id,
      vehicle: b.vehicle_plate || 'N/A',
      vehicleType: 'Car',
      user: b.user?.first_name ? `${b.user.first_name} ${b.user.last_name || ''}`.trim() : 'App User',
      time: b.created_at
        ? new Date(b.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        : '',
      status: toDashboardStatus(String(b.status || '')),
      amount: `₹${b.total_amount || 0}`,
      slot: b.slot_name || 'TBD',
    }));
  },

  getRecentAlerts: async (_tenantId: string) => {
    return [];
  }
};
