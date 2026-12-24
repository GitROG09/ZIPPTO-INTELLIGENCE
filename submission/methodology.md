# Methodology and limitations

## Scope and cleaning

The analysis uses the supplied 16-week order history and related customer,
store, rider, assignment and cost inputs. The launch cutoff is 28 September
2026 at 00:00 IST; post-launch results run through 22 November 2026. A night
order is created from 00:00 inclusive to 04:00 exclusive IST. The 16-week
delivered-order count and raw-data quality counts use the full history.

- Preserve original inputs. Normalize supported source timestamps to IST
  before applying the cutoff or night definition. Naive app timestamps are
  interpreted as IST; legacy POS timestamps are converted only when explicitly
  marked with a zero UTC offset. Ambiguous or unsupported timestamps are
  flagged rather than assigned an invented timezone.
- Standardize known city variants without overwriting their source values.
- Remove exact duplicate extra copies and collapse repeated identifiers only
  after transaction fields, normalized city and normalized timestamp have
  been verified equivalent. Unresolved conflicts are retained for review and
  quarantined from the delivered-order analysis.
- The delivered analytical set excludes non-delivered records, known test
  orders, unknown test flags and unresolved duplicate conflicts.
- Treat refunds as separate records. Only valid suffix-matched refunds linked
  to delivered orders and not quarantined are used in net-GMV and refund-rate
  calculations; ambiguous and unmatched refunds are not silently attributed.

The prior saved validation recorded **13 of 13** data-quality checks and
**161 of 161** SQL/Pandas comparisons passing. These are historical
implementation checks, not a new execution or independent human validation.
They do not establish that the source data or business assumptions are correct.

## Unit economics

- **Gross GMV** is delivered-order merchandise value before refunds.
- **Net GMV** is gross GMV less valid matched refunded GMV. It is not revenue.
- **Base net revenue** is `22% × (GMV − discount) + delivery fee`.
- **Base contribution margin** is base net revenue less the hourly rider cost,
  ₹7 packaging per delivered order and allocated eligible night-store cost.
  The supplied fixed cost is ₹2,300 per eligible store-night.
- Each active store-night's fixed cost is spread over that store-night's night
  orders. Any zero-order eligible store-night costs are pooled and spread
  across post-launch night orders so the fixed-cost total is not omitted.
- The supplied base revenue formula does not adjust for refunds. A separate
  sensitivity subtracts `22% × refunded GMV` from base contribution. Its
  treatment of discounts, delivery fees and other refund costs is limited by
  the unspecified inputs; it is not a replacement for the base formula.

Gross-GMV average order value is calculated per order. The night repeat rate
uses only customers with at least one night order. Refund rate is refunded GMV
divided by gross GMV, allocated to the original order's daypart. On-time
delivery means delivered minutes are at most promised minutes. These measures
are not interchangeable with contribution margin or revenue.

## Experiment design and results

The fee-waiver experiment compares **21,098 treatment** with **20,902 control**
assigned users. The assigned-user analysis includes non-purchasers as zero
orders, GMV and contribution; treatment is compared with control, not just
customers who ordered. The exception is night AOV: it is the average of each
night buyer's own AOV, conditional on a night purchase. Conditioning on a
post-assignment purchase limits causal interpretation of that comparison.

Each primary outcome uses a customer-level Welch test. The 95% percentile
bootstrap intervals resample customers within their assigned groups for
1,500 replicates. Holm adjustment covers the six primary Welch-test p-values;
the bootstrap intervals below are not multiplicity-adjusted.

| Outcome | Treatment − control | 95% bootstrap interval | Holm-adjusted p-value |
|---|---:|---:|---:|
| Night orders per assigned user | +0.0966 | [0.0665, 0.1259] | < 0.001 |
| Night conversion, proportion of assigned users | +0.003531 | [−0.004360, 0.011740] | 0.82551 |
| Night AOV, conditional on purchase | −₹0.45 | [−₹6.20, ₹5.47] | 0.88446 |
| Total day-and-night net GMV per assigned user | +₹72.66 | [₹35.59, ₹110.99] | 0.00055 |
| Total day-and-night contribution per assigned user | −₹14.16 | [−₹20.32, −₹8.04] | < 0.001 |
| Day orders per assigned user | +0.0326 | [−0.0283, 0.0935] | 0.82551 |

At the 5% Holm-adjusted threshold, the night-frequency increase, total net-GMV
increase and total contribution decrease are statistically significant; the
other three comparisons are not. Statistical significance does not establish
business importance: no minimum economically meaningful effect or contribution
hurdle was specified in advance.

The weekly panel includes all assigned users for each of eight weeks. Its
treatment-by-week joint Wald test uses customer-clustered standard errors and
found evidence that the effect varied by week (p < 0.001). The night-order
difference fell from approximately +0.0290 in week 1 to approximately zero in
week 8. This pattern is consistent with fading novelty, not proof of its cause.
Balance diagnostics and covariate-adjusted models are supplementary checks;
they do not prove randomization or eliminate all bias.

## Limitations and recommendations

The eight-week post-launch window does not establish durable behavior or
long-term profitability. Cost assumptions and refund treatment are simplified;
unmeasured costs, model error and source-data quality may change the result.
Descriptive city comparisons are not randomized city-level causal effects.
Historical forecasts should not be presented as current forward-looking
projections.

Do not expand or introduce blanket free delivery under the current economics.
Use controlled city-specific pilots, prioritize review of Hyderabad and
Gurugram, and test targeted incentives, minimum baskets and operational changes
against Finance-approved contribution-margin gates. Continue monitoring
incremental contribution, service quality and refunds.

These documents present aggregates, not customer records. Aggregation does not
guarantee anonymity: combinations with other releases or external information
can create disclosure risks. Independent review of the complete public package
and confirmation of redistribution and attribution terms remain necessary
before publication.
