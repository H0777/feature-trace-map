# Feature map · atlas-demo

<!-- living-feature-map:v1 BEGIN -->

### Feature links · atlas-demo

```mermaid
flowchart LR
  n0["#64;project · atlas-demo"]
  n1["confirm-booking · تأكيد الحجز / source"]
  n2["notice-delivery · إرسال الإشعار / source"]
  n3["reminder-plan · تذكير لاحق / planned"]
  n1 --> n2
  n2 --> n0
  n3 --> n1
```

<details><summary>Feature history · JSON</summary>

```json
{
  "history": [
    {
      "anchors": {
        "@project": "atlas-demo"
      },
      "record": {
        "id": "notice-delivery",
        "links": [
          "@project"
        ],
        "source": "src/notices.py",
        "status": "source",
        "title": "إرسال الإشعار"
      },
      "rev": 1,
      "utc": "2026-12-06T07:36:55.662209+00:00"
    },
    {
      "anchors": {},
      "record": {
        "id": "confirm-booking",
        "links": [
          "notice-delivery"
        ],
        "source": "src/booking.py",
        "status": "source",
        "title": "تأكيد الحجز"
      },
      "rev": 2,
      "utc": "2026-12-06T07:36:55.769534+00:00"
    },
    {
      "anchors": {},
      "record": {
        "id": "reminder-plan",
        "links": [
          "confirm-booking"
        ],
        "status": "planned",
        "title": "تذكير لاحق"
      },
      "rev": 3,
      "utc": "2026-12-06T07:36:55.875020+00:00"
    }
  ],
  "project": "atlas-demo",
  "schema": 1
}
```

</details>

<!-- living-feature-map:v1 END -->
