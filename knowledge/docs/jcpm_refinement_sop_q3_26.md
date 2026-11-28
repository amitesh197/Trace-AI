---
quarter: Q3'26
teams: ALL
title: JCPM refinement window SOP (synthetic)
---
# JCPM refinement window: standard operating procedure (Q3'26, synthetic)

## Purpose
This SOP describes how the ZS COR team runs the JCPM refinement window for the quarter, how rep changes flow into the
iConnect output, and how call plan questions are answered. It is a synthetic document for the TraceIQ prototype.

## Before the window opens
The input processing run builds mstr_cppa_srchb_univ, the universe shown in the JCPM UI. Drop reports are shared after
input processing so teams can see which customers were removed by the alignment refresh, forced deletes, the customer
status rule, the specialty include and exclude lists, and the 200-SI Kaiser affiliation exclusion.

## During the window
Reps can add customers, drop customers, change the target flag and change the sales direction. A rep may add a customer
that is aligned to another territory; the add is kept in iconnect_cp_out but still goes through the output rules. A daily
drop report is shared during the window. Adds of customers without a valid Veeva ID will be removed at output processing,
so reps should check Veeva status before adding.

## After the window closes
Output processing applies, in order: the ITCI exclusion for 106-NA, 106-NB and 106-NR; invalid Veeva removal; the Caplyta
HCP tier rule between NSS and NSR; ONC VSAP territory removal; IMM Derm mirroring for 200-SD; and the under-capacity flag.
Territories under capacity are highlighted in the output mail; no customers are added or dropped because of it.

## Answering questions
Every answer names the customer, the territory, the pipeline step and the rule, explains the business rule in plain words,
and states where the customer remains if it is still on the output in another territory. Unclear cases go to a COR
analyst for review before the reply is sent.

## Planning the next quarter
Reps preparing next quarter's call plan should test proposed adds and drops before the window: an add that conflicts
with another team's record (for example an NSR add for a tier 1-3 HCP who is an NSS target) will be removed, and drops in
a 200-SD territory are undone by mirroring if the customer stays in the paired territory.
