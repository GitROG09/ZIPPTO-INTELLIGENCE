# Business answers

These are the established challenge results, not a new analysis. Unless noted
otherwise, results cover delivered orders from 28 September through
22 November 2026, using India Standard Time (IST). Night means 00:00 inclusive
to 04:00 exclusive; day is the remaining time. Figures are rounded for display.
The [methodology](methodology.md) defines the measures and their limitations.

The linked SQL identifies the producing query for each answer. The queries
require authorized challenge inputs and analytical views that are not included
in this submission; they are not independently runnable from these documents.

## 1. How many delivered orders were retained over the 16 weeks?

**316,981** cleaned delivered orders. This answer covers all 16 weeks, not just
the post-launch period. [Query 1](../sql/03_business_questions.sql#L1).

## 2. How do cities rank by post-launch net GMV?

| Rank | City | Net GMV |
|---:|---|---:|
| 1 | Bengaluru | ₹32,123,771.74 |
| 2 | Mumbai | ₹29,164,027.49 |
| 3 | Gurugram | ₹17,017,372.66 |
| 4 | Hyderabad | ₹16,815,852.52 |

Net GMV is gross merchandise value less valid matched refunded GMV; it is not
revenue. The ranking includes day and night orders.
[Query 2](../sql/03_business_questions.sql#L5).

## 3. What share of post-launch orders occurred at night?

**16.89%**: 29,343 night orders out of 173,726 delivered orders.
[Query 3](../sql/03_business_questions.sql#L31).

## 4. How does average order value compare?

The gross-GMV average was **₹475.08 at night** and **₹575.30 during the day**.
This is an order-weighted average before refund adjustments.
[Query 4](../sql/03_business_questions.sql#L39).

## 5. How does on-time delivery compare?

**80.31% at night** versus **66.58% during the day**. On time means delivered
minutes were no greater than promised minutes.
[Query 5](../sql/03_business_questions.sql#L50).

## 6. Is the service profitable per order?

The supplied base contribution model gives **−₹21.52 per night order** and
**₹97.17 per day order**. In the separate refund sensitivity, these are
**−₹24.36** and **₹94.88**, respectively. Contribution margin is not net GMV
and does not include every possible business cost.
[Query 6](../sql/03_business_questions.sql#L62).

## 7. Which city has the weakest night contribution margin?

**Hyderabad**, at **−₹52.14 per night order**, across 5,061 night orders.
[Query 7](../sql/03_business_questions.sql#L81).

## 8. How often do night customers repeat?

**85.72%**: 7,687 of 8,968 customers with at least one post-launch night order
placed at least two night orders. This is conditional on having ordered at
night, not a repeat rate among all assigned users.
[Query 8](../sql/03_business_questions.sql#L88).

## 9. How do refund rates compare?

Refunded GMV as a percentage of gross GMV was **2.72% at night** and **1.81%
during the day**, classified by the original delivered order's daypart.
[Query 9](../sql/03_business_questions.sql#L103).

## 10. How many duplicate extra rows were removed?

**3,702** verified extra copies: **1,133** exact duplicates and **2,569**
additional semantically equivalent copies. Unresolved conflicts were
quarantined rather than assumed to be duplicates.
[Query 10](../sql/03_business_questions.sql#L122).

## 11. How many raw timestamps were explicitly marked UTC?

**102,224** rows had an explicit `Z` or zero-offset timestamp suffix. This
counts explicit markers, not every timestamp that might represent UTC.
[Query 11](../sql/03_business_questions.sql#L133).

## 12. Did free delivery increase night orders?

The treatment group averaged **0.746706 night orders per assigned user**
(15,754 orders; 21,098 assigned users), compared with **0.650129** in control
(13,589 orders; 20,902 assigned users): a **14.85% relative lift**.
[Query 12](../sql/03_business_questions.sql#L138) produces the group
statistics; the reported lift is from the established experiment analysis.

The treatment-minus-control difference was **0.0966 orders per assigned
user**, with a 95% bootstrap confidence interval of **[0.0665, 0.1259]** and
a Holm-adjusted Welch-test p-value **< 0.001**. More orders did not establish
profitability: total day-and-night contribution margin per assigned user was
lower under treatment. See the [experiment results](methodology.md#experiment-design-and-results).

## Decision

Do not expand the current service or roll out blanket free delivery on these
results. Redesign or restrict the offering and use controlled, city-specific
pilots with Finance-approved economic gates. Prioritize review of Hyderabad
and Gurugram; test targeted incentives, minimum baskets and operating changes
while monitoring incremental contribution, refunds and on-time performance.
