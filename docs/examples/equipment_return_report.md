# Evidence report: Acme Field Services - SOP-RET-004

**Status:** DRAFT - not reviewed (revision 1). Machine-generated; verify against sources.

## Flow check: **YES**

The flow is consistent with the sources: all automatic checks passed.

| Check | Result | Detail |
|---|---|---|
| Process found | PASS | 11 step(s) and decision(s) extracted. |
| Well-formed structure | PASS | Start, end and all connections are valid. |
| Every step is on a path from start to end | PASS | All steps are reachable and can finish. |
| Decisions have clear, labelled branches | PASS | Every branch point is an explicit decision with conditions. |
| Steps are evidence-backed | PASS | Every step is backed by a verified quote from the sources. |
| Arrows are evidence-backed | PASS | Every arrow is stated in the sources or follows from their structure. |
| No conflicting sources | PASS | No contradictions detected. |

- Not yet approved by a person.

_YES means consistent with the sources by every automatic check; it is not proof that the real process is correct._

**Provenance:** provider=offline-rules, model_id=rules-v2, prompt_version=extract-v4.1, generated_at=2026-12-10T17:52:25+00:00

## Sources

| ID | File | Type | SHA-256 | Warnings |
|---|---|---|---|---|
| S1 | equipment_return_sop.pdf | pdf | `48d9eaa48676` |  |

Source block coverage (verified citations): **100%**

| Block | Where | Kind | Status |
|---|---|---|---|
| S1-b1 | page 1 | text | cited |
| S1-b2 | page 2 | text | cited |

## Activities and decisions

| ID | Type | Label | Lane | Evidence status | Evidence |
|---|---|---|---|---|---|
| n1 | start | Start |  | derived |  |
| n2 | task | Receive the return request from the customer | Customer Service | supported | ✔ S1-b1 (page 1): "Receive the return request from the customer." |
| n3 | decision | Item is under warranty? | Customer Service | supported | ✔ S1-b1 (page 1): "Check whether the item is under warranty." |
| n4 | task | Issue a return authorization number (RMA) | Customer Service | supported | ✔ S1-b1 (page 1): "Issue a return authorization number (RMA)." |
| n5 | task | Receive the returned equipment and log the RMA in the inventory system | Warehouse Clerk | supported | ✔ S1-b1 (page 1): "Receive the returned equipment and log the RMA in the inventory system." |
| n6 | task | Inspect the returned equipment for damage and function | Quality Inspector | supported | ✔ S1-b2 (page 2): "Inspect the returned equipment for damage and function." |
| n7 | decision | Unit is repairable? | Quality Inspector | supported | ✔ S1-b2 (page 2): "Decide whether the unit is repairable." |
| n8 | task | Issue a credit note to the customer | Finance | supported | ✔ S1-b2 (page 2): "Issue a credit note to the customer." |
| n9 | task | Notify the customer that the return is closed | Customer Service | supported | ✔ S1-b2 (page 2): "Notify the customer that the return is closed." |
| n10 | task | Send a repair quotation to the customer | Customer Service | supported | ✔ S1-b1 (page 1): "If the item is not under warranty, send a repair quotation to the customer and end the process." |
| n11 | end | End |  | derived |  |
| n12 | task | Send it to the repair workshop | Quality Inspector | supported | ✔ S1-b2 (page 2): "If the unit is repairable, send it to the repair workshop and return to step 5 after repair." |
| n13 | task | Scrap the unit and record the disposal | Quality Inspector | supported | ✔ S1-b2 (page 2): "Otherwise, scrap the unit and record the disposal." |

## Relationships

| From | To | Condition | Evidence status | Evidence |
|---|---|---|---|---|
| Start | Receive the return request from the customer |  | derived |  |
| Receive the return request from the customer | Item is under warranty? |  | derived |  |
| Item is under warranty? | Send a repair quotation to the customer | no | supported | ✔ S1-b1: "If the item is not under warranty, send a repair quotation to the customer and end the process." |
| Send a repair quotation to the customer | End |  | derived |  |
| Item is under warranty? | Issue a return authorization number (RMA) | yes | derived |  |
| Issue a return authorization number (RMA) | Receive the returned equipment and log the RMA in the inventory system |  | derived |  |
| Receive the returned equipment and log the RMA in the inventory system | Inspect the returned equipment for damage and function |  | derived |  |
| Inspect the returned equipment for damage and function | Unit is repairable? |  | derived |  |
| Unit is repairable? | Send it to the repair workshop | yes | supported | ✔ S1-b2: "If the unit is repairable, send it to the repair workshop and return to step 5 after repair." |
| Send it to the repair workshop | Inspect the returned equipment for damage and function |  | supported | ✔ S1-b2: "If the unit is repairable, send it to the repair workshop and return to step 5 after repair." |
| Unit is repairable? | Scrap the unit and record the disposal | no | supported | ✔ S1-b2: "Otherwise, scrap the unit and record the disposal." |
| Scrap the unit and record the disposal | Issue a credit note to the customer |  | derived |  |
| Issue a credit note to the customer | Notify the customer that the return is closed |  | derived |  |
| Notify the customer that the return is closed | End |  | derived |  |

## Validation findings

- none

## Open questions

- none

## Review history

- not reviewed

_A verified quote proves the text exists in the source, not that the model interpreted it correctly. Approval by a reviewer does not establish absolute truth._
