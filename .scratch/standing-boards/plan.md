# A switchgear board that stands is charged only for the bays the design adds

Status: ready-for-agent

Follow-up of E6-09 (#3272). Agreed with the grid gatekeeper before the build.

## What was wrong

The grid study charged a bus nothing as soon as the campus file gave its board a short-circuit rating that is enough.
A design that adds a transformer or a unit to that board got the new bay free of charge.

## What is asked

1. The campus file can say that a board exists: `existing: true` at the grid connection or a bus. The rating
   (`ik_rated_ka`) says how strong it is, not that it stands.
2. A unit can say how much of it stands before the plan: `p_existing_mw`. The draft writes it by the rule the finance
   case uses for its baseline; a test holds both to the same answers.
3. A board that is marked, or whose rating is enough, is not bought. The bays the design adds are: the design's bays
   less those that stand, never below 0. A replaced element's bay is used again.
4. A marked board that is not strong enough is replaced whole, and the row says why. A marked board without a rating is
   kept, reads as not checked, and the design does not read as complete.
5. A rating without a mark: the row says that the file does not say whether the board exists (`not_costed`), and only
   the added bays are charged.
6. What the file does not say counts as new, and the row names it.
7. The least-cost selection, the joint optimisation and the equipment schedule count the same way. The grid operator's
   bay is in no count.
8. A board says when the UPS decides its type, worked out with the UPS feeding 1.2 times its rated current, and names
   the grid fault level it rests on.
9. A stored study with such a board from before this change reads as out of date.
10. No template name in the engine. No cost of the nine templates moves.
