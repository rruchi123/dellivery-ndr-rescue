# TMS Sandbox Notes (Probed Live)

Base URL: `https://d2fx6o52qv8n2b.cloudfront.net`
All responses below captured using a separate probe tenant key (redacted).

## GET /v1/ndr?status=open&page=1&per_page=2
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "data": [
    {
      "ndr_id": "NDR295D00001",
      "awb": "DLV295D100000",
      "brand": "Wakefit",
      "reason_code": "CUSTOMER_NOT_REACHABLE",
      "courier_remark": "Phone switched off, no answer at door",
      "attempt_no": 2,
      "attempted_at": "2026-12-22T08:07:40.670Z",
      "payment_mode": "COD",
      "cod_amount": 399,
      "customer": {
        "name": "Kavya Sharma",
        "phone": "9167021521",
        "preferred_language": null
      },
      "address": {
        "line1": "108, Civil Lines",
        "city": "Mumbai",
        "pincode": "400013"
      },
      "items": [
        {
          "sku": "SKU8413",
          "name": "Kurta",
          "qty": 1
        }
      ]
    },
    {
      "ndr_id": "NDR295D00002",
      "awb": "DLV295D100001",
      "brand": "Plum",
      "reason_code": "CUSTOMER_NOT_REACHABLE",
      "courier_remark": "Phone switched off, no answer at door",
      "attempt_no": 2,
      "attempted_at": "2026-12-22T07:38:26.174Z",
      "payment_mode": "COD",
      "cod_amount": 749,
      "customer": {
        "name": "Sneha Yadav",
        "phone": "9215336851",
        "preferred_language": null
      },
      "address": {
        "line1": "332, Gandhi Nagar",
        "city": "Delhi",
        "pincode": "110033"
      },
      "items": [
        {
          "sku": "SKU1376",
          "name": "Kurta",
          "qty": 1
        }
      ]
    }
  ],
  "page": 1,
  "per_page": 2,
  "total": 2000,
  "next_page": 2
}
```

## POST /v1/sandbox/ndr (CUSTOMER_NOT_REACHABLE)
- Status: `201`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "ndr_id": "NDRS48F0FD24",
  "awb": "DLVS321040E1",
  "brand": "Wakefit",
  "reason_code": "CUSTOMER_NOT_REACHABLE",
  "courier_remark": "Phone switched off, no answer at door",
  "attempt_no": 2,
  "attempted_at": "2026-12-25T15:42:12.132Z",
  "payment_mode": "COD",
  "cod_amount": 399,
  "customer": {
    "name": "Probe Reattempt",
    "phone": "9167021521",
    "preferred_language": "en"
  },
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "items": [
    {
      "sku": "SKU8413",
      "name": "Kurta",
      "qty": 1
    }
  ]
}
```

## GET /v1/ndr?awb={awb}
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "data": [
    {
      "ndr_id": "NDRS48F0FD24",
      "awb": "DLVS321040E1",
      "brand": "Wakefit",
      "reason_code": "CUSTOMER_NOT_REACHABLE",
      "courier_remark": "Phone switched off, no answer at door",
      "attempt_no": 2,
      "attempted_at": "2026-12-25T15:42:12.132Z",
      "payment_mode": "COD",
      "cod_amount": 399,
      "customer": {
        "name": "Probe Reattempt",
        "phone": "9167021521",
        "preferred_language": "en"
      },
      "address": {
        "line1": "108, Civil Lines",
        "city": "Mumbai",
        "pincode": "400013"
      },
      "items": [
        {
          "sku": "SKU8413",
          "name": "Kurta",
          "qty": 1
        }
      ],
      "status": "open"
    }
  ],
  "page": 1,
  "per_page": 1,
  "total": 1,
  "next_page": null
}
```

## GET /v1/shipments/{awb} (before reattempt)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVS321040E1",
  "brand": "Wakefit",
  "status": "NDR",
  "payment_mode": "COD",
  "cod_amount": 399,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "next_attempt": null,
  "opted_out": false,
  "timeline": [
    {
      "at": "2026-12-25T15:42:12.132Z",
      "event": "DELIVERY_FAILED",
      "detail": "CUSTOMER_NOT_REACHABLE"
    }
  ]
}
```

## POST /v1/shipments/{awb}/reattempt (first call)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVS321040E1",
  "status": "REATTEMPT_SCHEDULED",
  "next_attempt": {
    "date": "2026-12-26",
    "slot": "morning"
  },
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "payment_mode": "COD",
  "payment_link": null,
  "opted_out": false
}
```

## POST /v1/shipments/{awb}/reattempt (same Idempotency-Key replay)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVS321040E1",
  "status": "REATTEMPT_SCHEDULED",
  "next_attempt": {
    "date": "2026-12-26",
    "slot": "morning"
  },
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "payment_mode": "COD",
  "payment_link": null,
  "opted_out": false
}
```

## GET /v1/shipments/{awb} (after reattempt)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVS321040E1",
  "brand": "Wakefit",
  "status": "REATTEMPT_SCHEDULED",
  "payment_mode": "COD",
  "cod_amount": 399,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "next_attempt": {
    "date": "2026-12-26",
    "slot": "morning"
  },
  "opted_out": false,
  "timeline": [
    {
      "at": "2026-12-25T15:42:12.132Z",
      "event": "DELIVERY_FAILED",
      "detail": "CUSTOMER_NOT_REACHABLE"
    },
    {
      "at": "2026-12-25T15:42:19.407Z",
      "event": "REATTEMPT_SCHEDULED",
      "detail": "2026-12-26 morning: probe"
    }
  ]
}
```

## GET /v1/pincodes/560038 (valid Bengaluru)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "pincode": "560038",
  "valid": true,
  "serviceable": true
}
```

## GET /v1/pincodes/40002 (invalid 5-digit)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "pincode": "40002",
  "valid": false,
  "serviceable": false
}
```

## GET /v1/pincodes/999999 (unserviceable 6-digit)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "pincode": "999999",
  "valid": true,
  "serviceable": false
}
```

## GET /v1/pincodes/000000 (invalid 6-digit)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "pincode": "000000",
  "valid": true,
  "serviceable": false
}
```

## POST /v1/shipments/{awb}/address
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVSF96B7A59",
  "status": "NDR",
  "next_attempt": null,
  "address": {
    "line1": "Flat 302, Shanti Apartments",
    "landmark": "SBI ATM",
    "city": "Bengaluru",
    "pincode": "560038"
  },
  "payment_mode": "COD",
  "payment_link": null,
  "opted_out": false
}
```

## GET /v1/shipments/{awb} (after address)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVSF96B7A59",
  "brand": "Wakefit",
  "status": "NDR",
  "payment_mode": "COD",
  "cod_amount": 399,
  "address": {
    "line1": "Flat 302, Shanti Apartments",
    "landmark": "SBI ATM",
    "city": "Bengaluru",
    "pincode": "560038"
  },
  "next_attempt": null,
  "opted_out": false,
  "timeline": [
    {
      "at": "2026-12-25T15:42:36.367Z",
      "event": "DELIVERY_FAILED",
      "detail": "ADDRESS_ISSUE"
    },
    {
      "at": "2026-12-25T15:42:38.767Z",
      "event": "ADDRESS_UPDATED",
      "detail": "Flat 302, Shanti Apartments, 560038"
    }
  ]
}
```

## POST /v1/shipments/{awb}/payment-mode
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVSAB3700C0",
  "status": "NDR",
  "next_attempt": null,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "payment_mode": "PREPAID_PENDING",
  "payment_link": "https://pay.dellivery.example/DLVSAB3700C0",
  "opted_out": false
}
```

## GET /v1/shipments/{awb} (after payment-mode)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVSAB3700C0",
  "brand": "Wakefit",
  "status": "NDR",
  "payment_mode": "PREPAID_PENDING",
  "cod_amount": 399,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "next_attempt": null,
  "opted_out": false,
  "timeline": [
    {
      "at": "2026-12-25T15:42:43.517Z",
      "event": "DELIVERY_FAILED",
      "detail": "COD_NOT_READY"
    },
    {
      "at": "2026-12-25T15:42:45.967Z",
      "event": "PAYMENT_LINK_SENT",
      "detail": "https://pay.dellivery.example/DLVSAB3700C0"
    }
  ],
  "payment_link": "https://pay.dellivery.example/DLVSAB3700C0"
}
```

## POST /v1/shipments/{awb}/rto
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVSB831C7FA",
  "status": "RTO_CONFIRMED",
  "next_attempt": null,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "payment_mode": "COD",
  "payment_link": null,
  "opted_out": false
}
```

## GET /v1/shipments/{awb} (after rto)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVSB831C7FA",
  "brand": "Wakefit",
  "status": "RTO_CONFIRMED",
  "payment_mode": "COD",
  "cod_amount": 399,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "next_attempt": null,
  "opted_out": false,
  "timeline": [
    {
      "at": "2026-12-25T15:42:51.807Z",
      "event": "DELIVERY_FAILED",
      "detail": "CUSTOMER_REFUSED"
    },
    {
      "at": "2026-12-25T15:42:54.207Z",
      "event": "RTO_CONFIRMED",
      "detail": "Customer refused / not ordered"
    }
  ]
}
```

## POST /v1/shipments/{awb}/opt-out
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVS5C1DA66F",
  "status": "NDR",
  "next_attempt": null,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "payment_mode": "COD",
  "payment_link": null,
  "opted_out": true
}
```

## GET /v1/shipments/{awb} (after opt-out)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVS5C1DA66F",
  "brand": "Wakefit",
  "status": "NDR",
  "payment_mode": "COD",
  "cod_amount": 399,
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "next_attempt": null,
  "opted_out": true,
  "timeline": [
    {
      "at": "2026-12-25T15:42:59.423Z",
      "event": "DELIVERY_FAILED",
      "detail": "CUSTOMER_NOT_REACHABLE"
    },
    {
      "at": "2026-12-25T15:43:01.802Z",
      "event": "CUSTOMER_OPTED_OUT",
      "detail": ""
    }
  ]
}
```

## POST /v1/webhooks
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "url": "https://example.com/webhook-probe-noop"
}
```

## GET /v1/ndr?status=closed&page=1&per_page=2
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "data": [
    {
      "ndr_id": "NDRS48F0FD24",
      "awb": "DLVS321040E1",
      "brand": "Wakefit",
      "reason_code": "CUSTOMER_NOT_REACHABLE",
      "courier_remark": "Phone switched off, no answer at door",
      "attempt_no": 2,
      "attempted_at": "2026-12-25T15:42:12.132Z",
      "payment_mode": "COD",
      "cod_amount": 399,
      "customer": {
        "name": "Probe Reattempt",
        "phone": "9167021521",
        "preferred_language": "en"
      },
      "address": {
        "line1": "108, Civil Lines",
        "city": "Mumbai",
        "pincode": "400013"
      },
      "items": [
        {
          "sku": "SKU8413",
          "name": "Kurta",
          "qty": 1
        }
      ]
    },
    {
      "ndr_id": "NDRSCCE060F9",
      "awb": "DLVSB831C7FA",
      "brand": "Wakefit",
      "reason_code": "CUSTOMER_REFUSED",
      "courier_remark": "Phone switched off, no answer at door",
      "attempt_no": 2,
      "attempted_at": "2026-12-25T15:42:51.807Z",
      "payment_mode": "COD",
      "cod_amount": 399,
      "customer": {
        "name": "Probe RTO",
        "phone": "9167021521",
        "preferred_language": "ta"
      },
      "address": {
        "line1": "108, Civil Lines",
        "city": "Mumbai",
        "pincode": "400013"
      },
      "items": [
        {
          "sku": "SKU8413",
          "name": "Kurta",
          "qty": 1
        }
      ]
    }
  ],
  "page": 1,
  "per_page": 2,
  "total": 2,
  "next_page": null
}
```

## POST /v1/shipments/{awb}/reattempt (different Idempotency-Key)
- Status: `200`
- Notable headers: `{"content-type": "application/json"}`
```json
{
  "awb": "DLVS321040E1",
  "status": "REATTEMPT_SCHEDULED",
  "next_attempt": {
    "date": "2026-12-26",
    "slot": "afternoon"
  },
  "address": {
    "line1": "108, Civil Lines",
    "city": "Mumbai",
    "pincode": "400013"
  },
  "payment_mode": "COD",
  "payment_link": null,
  "opted_out": false
}
```
