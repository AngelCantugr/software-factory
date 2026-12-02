# Order lifecycle

An order moves through the statuses below. Only the transitions listed are allowed; anything
else is refused with `INVALID_TRANSITION`. The table is generated from
`software_factory.lifecycle.TRANSITIONS`; do not edit it by hand.

<!-- BEGIN GENERATED: lifecycle -->
| From | To |
| --- | --- |
| draft | sealed |
| sealed | cancelled, launching |
| launching | failed, running |
| running | cancelled, delivered, failed, partial |
| delivered | closed, landed |
| partial | closed |
| failed | closed |
| cancelled | closed |
| landed | (terminal) |
| closed | (terminal) |
<!-- END GENERATED: lifecycle -->
