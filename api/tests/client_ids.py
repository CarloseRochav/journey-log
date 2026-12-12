"""What the tests of client ids share: spec 09, slice 03."""

NIL = "00000000-0000-0000-0000-000000000000"
# Refused in SQL with JL422 invalid_id
UNUSABLE_IN_SQL = ["x", NIL]
# Refused by the request models with the usual 422
UNUSABLE_IN_API: list[object] = ["x", 1, NIL]
ID_TAKEN = (409, {"detail": "id_taken"})
