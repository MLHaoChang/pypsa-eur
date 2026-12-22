"""Read two selected owned network-case receipts; no execution or override."""
import copy
import hashlib
import math
import json

from harness.durable import network_guard
from harness import experiment_execution as engine
from services import experiments as ex
from services.reliability_goal import goal_free_config

_refuse = ex._refuse  # a bare name, so the error-kind manifest test sees the literal kinds

_ERRORS = {
    'selection': {'error_kind': 'invalid_experiment_comparison',
                  'message': 'Select two distinct owned network case receipts.'},
    'stale': {'error_kind': 'experiment_comparison_changed',
              'message': 'The comparison sources changed; inspect the current report before exporting.'},
}


class ReceiptMismatch(ValueError):
    """The case's saved network no longer has its receipt's exact input fingerprint."""


class EvidenceChanged(ValueError):
    """The case's run evidence no longer has its receipt's digest."""


class BaselineEvidenceChanged(ValueError):
    """The recorded baseline run's evidence no longer matches the preflight."""


def _load_case(record, data, saved=None):
    """(saved, basis): the case's saved context (loaded here, or `saved` when the
    caller loaded it after resolving access), checked against the receipt: its
    exact input fingerprint, then its run evidence digest."""
    from services import chat_tools, project_registry, run_evidence, workflow_tools as wt
    with chat_tools._acting() as (db, user):
        child = project_registry.resolve_project(db, user, data['case_project_id'])
        if saved is None:
            saved = wt._load_context(child)
        recorded = record['preflight']['case_checks'][0]['exact_input_fingerprint']
        if wt.matching_input_fingerprint(saved, recorded, exact=True) != recorded:  # any recipe (FP-OLD-1)
            raise ReceiptMismatch()
        manifest = run_evidence._load_run(project_registry.project_dir(child), str(child.id), data['run_id'])
        if not manifest or ex._digest(manifest) != data['evidence_sha256']:
            raise EvidenceChanged()
        return saved, dict(mode=manifest['mode'], objective_basis='recorded_solver_objective',
            window='full_prepared_horizon', objective_unit=data['objective_unit'], **basis_digests(saved))


#: The largest basis `_basis_digest` hashes. The largest realistic one, three
#: investment periods of a full hourly year (26,280 snapshots), measured
#: 4.0 MB for the snapshot index and 5.1 MB for the weightings; the cap leaves
#: twelve times that.
MAX_BASIS_BYTES = 64 * 1024 * 1024


def _basis_digest(value):
    """`ex._digest` with the basis cap in place of the plan's (ui-modern 08).

    The snapshot index and weightings are the run's own data, not user input,
    and a three-period 504-snapshot index is already 77,790 bytes, past the
    64 KiB a plan may take. The bytes hashed and the refusals are `ex._digest`'s,
    so every index that passed the plan limit keeps the digest saved records
    hold."""
    try:
        blob = json.dumps(value, sort_keys=True, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        _refuse('invalid_experiment', 'The plan must contain bounded finite JSON values.', 422)
    if len(blob) > MAX_BASIS_BYTES:
        _refuse('horizon_too_large_to_compare', 'The run\'s horizon is too large to compare.', 422)
    return hashlib.sha256(blob).hexdigest()


def basis_digests(saved):
    """The horizon, weights and solver settings a saved case was solved on
    (shared with LC-18's sensitivity comparison)."""
    from services import workflow_tools as wt
    n = saved.network
    return dict(
        snapshots_sha256=_basis_digest(wt._exact_frame_json(n.snapshots.to_series().to_frame())),
        weights_sha256=_basis_digest([wt._exact_frame_json(n.snapshot_weightings),
            wt._exact_frame_json(n.investment_period_weightings)]),
        solver_config_sha256=ex._digest(goal_free_config(saved.solver_state['solver_config'])))


def _start(record):
    out = dict(experiment_id=record['experiment_id'], plan_sha256=record.get('plan_sha256'),
        preflight_sha256=ex._digest(record.get('preflight')), status='planned',
        result_available=False, case_project_id=None, job_id=None, run_id=None,
        evidence_sha256=None, cancelled=False, last_error=None,
        case_effects_reserved=False, retry_available=False,
        declared_cases=copy.deepcopy(ex._plan(record)['cases']))
    if '_case_id' in record:
        out['case_id'] = record['_case_id']
    return out


def adapter_available(record):
    return record['domain'] == 'network' and len(record['cases']) == 1 and bool(record.get('preflight'))


def _verify(root, record, ledger, out):
    """Observe the case from its ledger copy (`engine._observe` resolves the case
    project before it reads anything of it) into `out`; the observed receipt
    when it completed and its recorded baseline evidence is intact, else None.
    Writes nothing, so it may run without `experiments._LOCK` on a copy."""
    data = engine._observe(record, ledger)
    view = engine._view(record, data, root=root, ledger=ledger)
    out.update({k: view[k] for k in ('status', 'case_project_id', 'job_id', 'run_id',
        'evidence_sha256', 'cancelled', 'last_error', 'case_effects_reserved')})
    if data['status'] != 'completed':
        return None
    if record.get('baseline_run_id'):
        from services import run_evidence
        source = run_evidence.get_run_evidence(record['baseline_run_id'])
        expected = record['preflight']['baseline']
        if (source['status'] != 'completed' or not source['evidence_available']
                or source['fingerprint'] != expected['input_fingerprint']
                or ex._digest(source) != expected['evidence_sha256']):
            raise BaselineEvidenceChanged()
    return data


def _case(root, record):
    out = _start(record)
    basis = None
    if record['domain'] == 'commercial' and record.get('preflight') and not ex.unsupported_reason(
            record['domain'], record['cases']):
        from harness import experiment_commercial as commercial
        return commercial.comparison_case(root, record, out)
    if not adapter_available(record):
        unsupported = ex.unsupported_reason(record['domain'], record['cases'])
        out.update(status='unavailable', last_error='experiment_domain_unsupported' if unsupported
                   else 'experiment_adapter_unavailable')
        return out, basis
    try:
        ledger = engine._read(root, record)
        if ledger is not None:
            data = _verify(root, record, ledger, out)
            if data is not None:
                _saved, basis = _load_case(record, data)
                out.update(result_available=True, objective=data['objective'], objective_unit=data['objective_unit'])
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, ex.HTTPException):
        out.update(status='unavailable', result_available=False, last_error='experiment_source_unavailable')
        out.pop('objective', None)
        out.pop('objective_unit', None)
    return out, basis


def compare_experiments(experiment_id: str, baseline_experiment_id: str,
                        case_id: str | None = None, baseline_case_id: str | None = None) -> dict:
    with network_guard():
        root, project, owner = ex._authority()
        with ex._LOCK, ex._transaction(root):
            ex._load_index(root)
            # Resolve both scopes before producing any source details.
            record, reference = [ex._read_record(root, eid, project, owner)
                                 for eid in (experiment_id, baseline_experiment_id)]
            if (len(record['cases']) == 2 and case_id is None
                    or len(reference['cases']) == 2 and baseline_case_id is None
                    or experiment_id == baseline_experiment_id and case_id == baseline_case_id):
                raise ex.HTTPException(422, dict(_ERRORS['selection']))
            from harness.experiment_two_case import select_case
            if case_id is not None:
                record = select_case(record, case_id)
            if baseline_case_id is not None:
                reference = select_case(reference, baseline_case_id)
            case, case_basis = _case(root, record)
            base, base_basis = _case(root, reference)
            reasons = []
            for role, result in (('case', case), ('baseline_case', base)):
                if not result['result_available']:
                    reasons.append(role + '_unavailable')
            a, b = record.get('preflight'), reference.get('preflight')
            if not a or not b or a['exact_input_fingerprint'] != b['exact_input_fingerprint']:
                reasons.append('prepared_baselines_differ')
            if a and b and a['baseline'] != b['baseline']:
                reasons.append('baseline_evidence_differs')
            commercial = record['domain'] == reference['domain'] == 'commercial'
            if record['domain'] != reference['domain']:
                # A step's absolute NPV and a solver objective are never paired (live-voice 24 PR-B, C8).
                reasons.append('comparison_kind_differs')
            elif (commercial and case_basis is not None and base_basis is not None
                    and case_basis['currency'] != base_basis['currency']):
                reasons.append('comparison_currency_differs')  # GK B (111) P7
            elif case_basis is not None and base_basis is not None and case_basis != base_basis:
                reasons.append('comparison_basis_differs')
            out = dict(version=1, protocol='commercial-case-comparison/1' if commercial else 'network-case-comparison/1',
                project_id=project,
                case=case, baseline_case=base, comparable=not reasons,
                status='completed' if not reasons else 'partial' if case['result_available'] or base['result_available'] else 'unavailable',
                incomparable_reasons=reasons, basis=case_basis if not reasons else None,
                inputs_differ=(a['case_checks'][0]['exact_input_fingerprint'] != b['case_checks'][0]['exact_input_fingerprint'])
                    if a and b and len(record['cases']) == len(reference['cases']) == 1 else None,
                deltas={}, note='Delta is case minus baseline_case from verified recorded solver objectives only. '
                    'Declared input changes are shown for both cases. No input was restored, no work was executed '
                    'and no checked-answer or full engineering-cost certification is implied.')
            if commercial:
                out.update(inputs_differ=case.get('key') != base.get('key') if not reasons else None,
                    note='Delta is case minus baseline_case from the verified run evidence of two investment-case '
                         'sensitivity steps (absolute NPV and IRR on the same saved project and assumptions). '
                         'No input was restored, no work was executed and no checked-answer certification is implied.')
                if not reasons:
                    from harness import experiment_commercial as commercial_adapter
                    found = commercial_adapter.deltas(case, base)
                    if found is None:
                        out.update(comparable=False, status='unavailable', basis=None,
                                   incomparable_reasons=['nonfinite_delta'])
                    else:
                        out['deltas'] = found
            elif not reasons:
                delta = case['objective'] - base['objective']
                pct = delta / base['objective'] * 100 if base['objective'] else None
                if not math.isfinite(delta) or pct is not None and not math.isfinite(pct):
                    out.update(comparable=False, status='unavailable', basis=None, incomparable_reasons=['nonfinite_delta'])
                else:
                    out['deltas']['objective'] = dict(case=dict(value=case['objective'], unit=case['objective_unit']),
                        baseline_case=dict(value=base['objective'], unit=base['objective_unit']),
                        delta=dict(value=delta, unit=case['objective_unit']), delta_pct=pct)
            out['comparison_sha256'] = ex._digest(out)
            return out


def export_experiment_comparison(experiment_id: str, baseline_experiment_id: str, comparison_sha256: str,
                                case_id: str | None = None, baseline_case_id: str | None = None) -> dict:
    from services.chat_tools import _save_agent_export
    with network_guard():
        root, _project, _owner = ex._authority()
        with ex._LOCK, ex._transaction(root):
            report = compare_experiments(experiment_id, baseline_experiment_id, case_id, baseline_case_id)
            if comparison_sha256 != report['comparison_sha256']:
                raise ex.HTTPException(409, dict(_ERRORS['stale']))
            payload = json.dumps(report, sort_keys=True, allow_nan=False, indent=2).encode('utf-8')
            meta = _save_agent_export(payload, 'experiment_comparison_' + report['comparison_sha256'][:16] + '.json',
                                      'application/json')
            return dict(meta, comparison_sha256=report['comparison_sha256'], comparable=report['comparable'])
