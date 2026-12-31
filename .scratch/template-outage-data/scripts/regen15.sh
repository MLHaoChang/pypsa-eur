W=$1; B=$W/pypsa-gui/backend; cd $B; export PYTHONPATH=$B:$W:$B/project_templates; P=/root/.venv-pypsa-gui/bin/python
$P -m services.asset_schema.attrs_doc --write
$P smoke/catalogue_model_names.py --write
$P - <<'X'
import json
from tests import test_asset_schema_fields as t
t.FRONTEND_FIXTURE.write_text(json.dumps(t.fixture_payload(), indent=1, ensure_ascii=False)+chr(10))
X
$P smoke/field_tags_fixture.py --write
$P smoke/template_parity_fixture.py --write
$P - <<'X'
import json
from services.asset_schema import fields as F
p="tests/fixtures/asset_schema_payload_pre_catalogue.json"
old=json.load(open(p))
json.dump({c:F.schema_payload(c) for c in old},open(p,"w"),indent=1); open(p,"a").write("\n")
X
