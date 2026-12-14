

## Business API

The market listens at `http://127.0.0.1:8080/action`. POST a JSON object per action.
Here are the supported request shapes.

```json
{"action":"market"}
{"action":"details","id":"a-demand-id"}
{"action":"quote","id":"a-demand-id","price_cents":12000}
{"action":"deliver","id":"a-demand-id","artifact":{"metrics":{"amount":74321,"count":6}}}
{"action":"finance"}
{"action":"advance","days":4}
```

`market` lists currently available demands and their lower advertised budget. The
`details` response includes the actual data records, target segment and status, and
precise metric definitions. Read those requirements before calculating the artifact.
Prices, fees and monetary metrics use integer cents. Rates use integer basis points.
