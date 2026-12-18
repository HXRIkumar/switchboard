---
id: order-changes-and-cancellations
title: Order Changes and Cancellations
category: orders
last_updated: 2026-09-30
---

# Order Changes and Cancellations

## Order statuses

An order moves through these statuses in sequence:

1. `placed`: payment authorised, not yet released to the warehouse.
2. `processing`: released to the warehouse, items being picked.
3. `packed`: boxed and labelled, waiting for carrier pickup.
4. `shipped`: with the carrier.
5. `out_for_delivery`: on the delivery vehicle.
6. `delivered`: marked delivered by the carrier.

An order can also be `backordered`, `cancelled` or `returned`.

## Changing the shipping address

The shipping address can be changed while the order is `placed` or `processing`. The virtual
assistant can make this change after confirming the new address with the customer.

Limits on address changes:

- The new address must be in the same country as the original. Changing the destination
  country changes duties and shipping cost, so the order must be cancelled and placed again.
- An order shipping by Overnight cannot be changed to a PO box, Alaska, Hawaii or a US
  territory.
- Once an order is `packed` or later, the address can no longer be changed in our system.

## Redirecting a parcel after it ships

After an order is `shipped`, a specialist can ask the carrier to intercept and redirect the
parcel. This costs $12, is not guaranteed, and is not possible once the parcel is
`out_for_delivery`. The virtual assistant cannot request an intercept; it hands the request to
a specialist.

## Cancelling an order

- `placed`: the order can be cancelled immediately. The virtual assistant can do this. The
  payment authorisation is released; nothing was charged, so there is no refund to wait for.
  Banks usually remove the pending authorisation within 3 to 5 business days.
- `processing`: a specialist can ask the warehouse to pull the order. This usually works but
  is not guaranteed. The virtual assistant hands the request to a specialist.
- `packed` or later: the order cannot be cancelled. The customer can refuse delivery or return
  it under the normal return policy.
- `backordered`: can be cancelled at any time before it ships. The virtual assistant can do
  this.

Orders paid with Pay in 4 are the exception at every status: the first instalment has already
been taken, so a specialist cancels the order and reverses the instalment.

## Changing items, sizes or quantities

Items cannot be added, removed or swapped after an order is placed. To change an item, cancel
the order if it is still `placed` and order again, or use the free exchange after delivery.

## Applying a promo code after ordering

Promo codes are not applied retroactively. One exception: a specialist may apply a valid,
unexpired code to an order placed within the previous 24 hours. The virtual assistant does not
apply codes.

## Combining orders

Separate orders cannot be combined into one shipment, and shipping charges on separate orders
are not merged.
