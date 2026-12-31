# Saving a member list compares it with the one it was made from

Status: ready-for-agent

`PUT /projects/{name}/members` replaces the whole set. The request should carry the list (or its digest) it was made from; if the stored list has changed, the answer is 409 with the new list. The new page (CX-062) already treats 409 this way. Reviews: GK app, Security, second pass.
