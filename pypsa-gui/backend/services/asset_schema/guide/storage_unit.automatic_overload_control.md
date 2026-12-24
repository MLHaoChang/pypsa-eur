## What it means

This says whether a control starts the battery by itself within seconds when a grid connection is overloaded, for example because the other connection has failed. Only then does the battery count at a grid connection that is still in use. Without it, the battery still does its planned work, such as peak shaving, and it counts in full when no grid connection is left. Only the reliability simulation reads it, and only for batteries; the dispatch does not.

## Example

A site has two connections of 60 MW and a load of 80 MW. When one fails, a battery of 20 MW helps only if its control starts it before the other connection trips.
