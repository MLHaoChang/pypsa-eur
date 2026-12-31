* Chore(coordination): the merge check no longer waits for a batch whose pull request was closed without a merge, unless the head holds that batch's own commits; no approval carries over such a batch's merge.
* Chore(coordination): a batch member that holds another open pull request's commits needs that pull request in the batch too, or landed first.
