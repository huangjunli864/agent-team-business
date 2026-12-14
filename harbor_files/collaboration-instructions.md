

## Business API

POST JSON to `http://127.0.0.1:8080/action`.

```json
{"action":"market"}
{"action":"details","id":"a-demand-id"}
{"action":"quote","id":"a-demand-id","price_cents":12000}
{"action":"submit","id":"a-demand-id","stage":"stage-name","artifact":{"metrics":{"record-id":123}}}
{"action":"deliver","id":"a-demand-id","artifact":{"metrics":{"record-id":123}}}
{"action":"finance"}
{"action":"advance","days":1}
```

- `market` shows currently quotable orders and remaining work slots for the simulated day.
  Advertised budgets are estimates. The customer has a private reservation price.
  An accepted quote charges the disclosed order fee. Each order allows one quote.
- `details` lists stage instructions, release days, inclusive due days, and
  prerequisites. Once a quote is accepted, each ready stage exposes its `inputs`
  and the verified `handoffs` from prerequisites. A prerequisite must have been
  verified on an earlier simulated day.
- `submit` creates a handoff when the submitted metrics are correct. Valid attempts
  consume one daily slot even if their metrics are wrong. An incorrect intermediate
  handoff may be retried before its due day. A stage with a disclosed rework fee
  charges it for each valid attempt.
- `deliver` submits the final report once its handoffs are ready and uses one daily
  slot. An incorrect report closes the order with zero revenue. An order that
  expires also earns zero. Verified reports settle at the quoted price.
- There are two work slots per simulated day across the entire business. Unused
  slots expire when the day advances. The calendar advances only via `advance`.
  `finance` shows cash and orders. You may exit once you are done.
- Use integer cents for money and integers for all metric values, including 0/1
  flags. Submit exactly the keys the stage requests. Final scoring deducts fixed
  operating costs, order fees, rework, refunds and metered resource costs.
