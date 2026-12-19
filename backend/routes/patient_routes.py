from flask import Blueprint, Response, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_hospital_access
from services.errors import APIError
from services.patient_service import (
    create_patient,
    delete_patient,
    get_patient_by_id,
    import_patients_from_csv,
    list_patients,
    restore_patient,
    update_patient,
    update_patient_consent,
)
from services.validation import parse_pagination, validate_required_fields

patient_bp = Blueprint("patients", __name__, url_prefix="/api/patients")


@patient_bp.route("", methods=["GET"])
@require_hospital_access()
def get_patients():
    """List patient contacts strictly scoped to the caller's verified hospital."""
    page, limit, offset = parse_pagination(request.args)
    include_deleted = request.args.get("include_deleted", "").lower() == "true" and g.current_admin["role"] == "admin"
    result = list_patients(
        hospital_id=g.hospital_id,
        search=request.args.get("search"),
        department=request.args.get("department"),
        consent_status=request.args.get("consent_status"),
        page=page,
        limit=limit,
        offset=offset,
        include_deleted=include_deleted,
    )
    return jsonify(result), 200


@patient_bp.route("", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def add_patient():
    """Create a new patient contact (consent defaults to 'pending')."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["full_name", "phone_number"])
    patient = create_patient(
        g.hospital_id,
        data,
        admin_id=g.current_admin["id"],
        actor_role=g.current_admin["role"],
    )
    return jsonify({"message": "Patient contact created.", "patient": patient}), 201


@patient_bp.route("/<int:patient_id>", methods=["GET"])
@require_hospital_access()
def get_patient(patient_id):
    """Fetch a single patient contact with consent audit history."""
    include_deleted = request.args.get("include_deleted", "").lower() == "true" and g.current_admin["role"] == "admin"
    patient = get_patient_by_id(g.hospital_id, patient_id, include_deleted=include_deleted)
    return jsonify({"patient": patient}), 200


@patient_bp.route("/<int:patient_id>", methods=["PUT"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def edit_patient(patient_id):
    """Update a patient contact."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    patient = update_patient(
        g.hospital_id,
        patient_id,
        data,
        admin_id=g.current_admin["id"],
        actor_role=g.current_admin["role"],
    )
    return jsonify({"message": "Patient contact updated.", "patient": patient}), 200


@patient_bp.route("/<int:patient_id>/consent", methods=["PATCH"])
@require_hospital_access()
def patch_consent(patient_id):
    """Update patient opt-in / opt-out consent status (non-admins may only opt out or mark pending)."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["consent_status"])
    patient = update_patient_consent(
        hospital_id=g.hospital_id,
        patient_id=patient_id,
        consent_status=data["consent_status"],
        reason=data.get("reason"),
        admin_id=g.current_admin["id"],
        actor_role=g.current_admin["role"],
    )
    log_admin_action(
        g.current_admin["id"],
        "patient.consent_updated",
        resource_type="patient",
        resource_id=patient_id,
        details={"new_status": patient["consent_status"], "hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Patient consent updated.", "patient": patient}), 200


@patient_bp.route("/<int:patient_id>", methods=["DELETE"])
@require_hospital_access(roles=["admin"])
def remove_patient(patient_id):
    """Soft-delete a patient contact while preserving audit & consent history."""
    delete_patient(g.hospital_id, patient_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "patient.soft_deleted",
        resource_type="patient",
        resource_id=patient_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Patient contact deleted."}), 200


@patient_bp.route("/<int:patient_id>/restore", methods=["POST"])
@require_hospital_access(roles=["admin"])
def restore_deleted_patient(patient_id):
    """Restore a soft-deleted patient contact with 'pending' consent status."""
    patient = restore_patient(g.hospital_id, patient_id, admin_id=g.current_admin["id"])
    log_admin_action(
        g.current_admin["id"],
        "patient.restored",
        resource_type="patient",
        resource_id=patient_id,
        details={"hospital_id": g.hospital_id},
    )
    return jsonify({"message": "Patient contact restored.", "patient": patient}), 200


@patient_bp.route("/csv-template", methods=["GET"])
@require_hospital_access()
def download_csv_template():
    """Return a downloadable sample CSV template for patient contact imports."""
    csv_sample = (
        "full_name,phone_number,patient_code,preferred_language,department,tags,consent_status,notes\n"
        "Aarav Sharma,+919876543210,PAT-1001,en,Cardiology,outpatient;annual-checkup,pending,Prefers morning reminders\n"
        "Priya Nair,+919123456780,PAT-1002,en,Pediatrics,vaccination,opted_in,\n"
    )
    return Response(
        csv_sample,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=patient_contacts_template.csv"},
    )


@patient_bp.route("/import-csv", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def upload_patients_csv():
    """Validate and bulk import patient contacts from a CSV file."""
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        raise APIError("Please upload a CSV file in the 'file' form field.", 400)

    if not uploaded.filename.lower().endswith(".csv"):
        raise APIError("Only .csv files are accepted.", 400)

    file_bytes = uploaded.read()
    if not file_bytes:
        raise APIError("Uploaded CSV file is empty.", 400)

    duplicate_mode = (request.form.get("duplicate_mode") or "skip").strip().lower()
    summary = import_patients_from_csv(
        hospital_id=g.hospital_id,
        file_bytes=file_bytes,
        admin_id=g.current_admin["id"],
        duplicate_mode=duplicate_mode,
        actor_role=g.current_admin["role"],
    )
    log_admin_action(
        g.current_admin["id"],
        "patient.csv_imported",
        resource_type="patient",
        details={
            "hospital_id": g.hospital_id,
            "inserted": summary["inserted"],
            "updated": summary["updated"],
            "skipped": summary["skipped"],
            "failed_count": summary["failed_count"],
        },
    )
    return jsonify({"message": "CSV import processed.", "summary": summary}), 200
