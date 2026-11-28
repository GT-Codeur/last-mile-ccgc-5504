#!/usr/bin/env bash
# End-to-end check of the whole flow. Run AFTER: docker compose up -d --build
set -e
U=http://localhost:8001; D=http://localhost:8002; P=http://localhost:8003; N=http://localhost:8004
json() { python3 -c "import sys,json; print(json.load(sys.stdin)['$1'])"; }
H='Content-Type: application/json'

echo "1) Health checks"
for url in $U $D $P $N; do curl -sf $url/health; echo; done

echo "2) User Service: register + login"
EMAIL="customer$RANDOM@example.com"
curl -sf -X POST $U/users -H "$H" \
  -d "{\"email\":\"$EMAIL\",\"full_name\":\"Test Customer\",\"password\":\"password123\"}" > /dev/null
TOKEN=$(curl -sf -X POST $U/auth/login -H "$H" -d "{\"email\":\"$EMAIL\",\"password\":\"password123\"}" | json access_token)
curl -sf $U/auth/me -H "Authorization: Bearer $TOKEN"; echo

echo "3) Parcel Service: register a parcel"
PARCEL=$(curl -sf -X POST $P/parcels -H "$H" \
  -d "{\"sender_name\":\"Shop A\",\"recipient_name\":\"Test Customer\",\"recipient_email\":\"$EMAIL\",\"delivery_address\":\"1 Main St, Mississauga\",\"weight_kg\":2.5}")
PARCEL_ID=$(echo "$PARCEL" | json id); TRACKING=$(echo "$PARCEL" | json tracking_number)
echo "parcel id = $PARCEL_ID, tracking = $TRACKING"

echo "4) Dispatching Service: assign the parcel to a driver"
DISPATCH_ID=$(curl -sf -X POST $D/dispatches -H "$H" \
  -d "{\"parcel_id\":\"$PARCEL_ID\",\"driver_name\":\"Driver One\",\"vehicle\":\"Van 12\"}" | json id)
echo "dispatch id = $DISPATCH_ID"
echo "   parcel status should now be DISPATCHED:"
curl -sf $P/parcels/$PARCEL_ID | json status

echo "5) Dispatching moves the delivery forward (each step updates the parcel)"
for s in IN_TRANSIT OUT_FOR_DELIVERY DELIVERED; do
  curl -sf -X PATCH $D/dispatches/$DISPATCH_ID/status -H "$H" -d "{\"status\":\"$s\"}" | json status
done

echo "6) Track the parcel (history should have 5 entries)"
curl -sf $P/parcels/track/$TRACKING | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['status'], len(d['history']), 'history entries')"

echo "7) A change after DELIVERED must fail with 409"
curl -s -o /dev/null -w "HTTP %{http_code}\n" -X PATCH $D/dispatches/$DISPATCH_ID/status -H "$H" -d '{"status":"IN_TRANSIT"}'

echo "8) Notification Service (Redis): 5 alerts expected for this customer"
sleep 1
curl -sf "$N/notifications?recipient=$EMAIL" | python3 -c "import sys,json; print(len(json.load(sys.stdin)), 'notifications')"
echo "Open http://localhost:8025 to see the emails in the Mailpit inbox"

echo "ALL CHECKS DONE"
