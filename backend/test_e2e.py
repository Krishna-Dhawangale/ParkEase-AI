import asyncio
from app.core.database import AsyncSessionLocal
from app.core.security import create_access_token
from sqlalchemy import text
import requests

async def test():
    async with AsyncSessionLocal() as db:
        res = await db.execute(text('SELECT id FROM users LIMIT 1'))
        user_id = res.scalar()
        token = create_access_token(str(user_id))
        
        headers = {
            'Authorization': f'Bearer {token}',
            'Origin': 'http://localhost:5173'
        }
        
        # Step 1: Create booking
        body = {
            'facility_id': 'd5febb7e-0685-474b-84dc-46e286f5716c',
            'floor_id': 'fl_7faa8b83c3',
            'slot_id': 'slot-5',
            'vehicle_id': 'demo-vehicle-id',
            'start_time': '2026-08-17T14:00:00Z',
            'end_time': '2026-08-17T16:00:00Z'
        }
        r = requests.post('http://localhost:8000/api/v1/bookings/', json=body, headers=headers)
        print(f'Step 1 - Create Booking: {r.status_code}')
        if r.status_code != 201:
            print('  ERROR:', r.text)
            return
        
        booking = r.json()['data']
        booking_id = booking['id']
        print(f'  Booking ID: {booking_id}')
        
        # Step 2: Create payment order
        r2 = requests.post('http://localhost:8000/api/v1/payments/create-order', 
                          json={'booking_id': booking_id}, headers=headers)
        print(f'Step 2 - Create Order: {r2.status_code}')
        if r2.status_code != 200:
            print('  ERROR:', r2.text)
            return
        
        order = r2.json()['data']
        print(f'  Order ID: {order["order_id"]}')
        print(f'  Key: {order["key"]}')
        print(f'  Amount: {order["amount"]}')
        print(f'  Currency: {order["currency"]}')
        print('  === FULL E2E FLOW WORKS! ===')

asyncio.run(test())
