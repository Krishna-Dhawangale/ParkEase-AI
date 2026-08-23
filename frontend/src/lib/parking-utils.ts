/**
 * Calculate the availability status of a parking facility based on slots.
 * @param availableSlots Number of slots currently available
 * @param totalCapacity Total number of slots in the facility
 * @returns 'High' | 'Limited' | 'Full'
 */
export function getAvailabilityStatus(availableSlots: number, totalCapacity: number): 'High' | 'Limited' | 'Full' {
  if (totalCapacity <= 0) return 'Full';
  if (availableSlots <= 0) return 'Full';
  
  const percentage = (availableSlots / totalCapacity) * 100;
  
  if (percentage >= 40) return 'High';
  return 'Limited';
}
