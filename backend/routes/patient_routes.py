import json
from flask import Blueprint, Response, g, jsonify, request

from services.audit_service import log_admin_action
from services.auth_service import require_hospital_access
from services.errors import APIError
from services.patient_service import (
    create_patient,
    delete_patient,
    export_patients_csv,
    get_patient_by_id,
    import_patients_from_csv,
    list_hospital_tags,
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
        category=request.args.get("category"),
        consent_status=request.args.get("whatsapp_status") or request.args.get("consent_status"),
        tag=request.args.get("tag"),
        gender=request.args.get("gender"),
        min_age=request.args.get("min_age"),
        max_age=request.args.get("max_age"),
        sort_by=request.args.get("sort_by", "id"),
        sort_dir=request.args.get("sort_dir", "desc"),
        page=page,
        limit=limit,
        offset=offset,
        include_deleted=include_deleted,
    )
    return jsonify(result), 200


@patient_bp.route("/tags", methods=["GET"])
@require_hospital_access()
def get_tags():
    """Return distinct normalized tags and patient counts for this hospital."""
    return jsonify({"tags": list_hospital_tags(g.hospital_id)}), 200


@patient_bp.route("/export-csv", methods=["GET"])
@require_hospital_access()
def download_patients_csv():
    """Export active patients in the caller's hospital as a formula-safe CSV."""
    csv_text = export_patients_csv(
        hospital_id=g.hospital_id,
        consent_status=request.args.get("whatsapp_status") or request.args.get("consent_status"),
        department=request.args.get("department"),
        tag=request.args.get("tag"),
    )
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=hospital_patients_export.csv"},
    )


@patient_bp.route("", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager", "staff"])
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
    log_admin_action(
        g.current_admin["id"],
        "patient.created",
        resource_type="patient",
        resource_id=patient["id"],
        hospital_id=g.hospital_id,
        details={"hospital_id": g.hospital_id, "consent_status": patient["consent_status"]},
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
@require_hospital_access(roles=["admin", "campaign_manager", "staff"])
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
    log_admin_action(
        g.current_admin["id"],
        "patient.updated",
        resource_type="patient",
        resource_id=patient_id,
        hospital_id=g.hospital_id,
        details={"hospital_id": g.hospital_id, "consent_status": patient["consent_status"]},
    )
    return jsonify({"message": "Patient contact updated.", "patient": patient}), 200


@patient_bp.route("/<int:patient_id>/consent", methods=["PATCH"])
@require_hospital_access()
def patch_consent(patient_id):
    """Update patient WhatsApp subscription status (subscribed/unsubscribed or legacy opted_in/opted_out/pending)."""
    data = request.get_json(silent=True) or {}
    pref_value = data.get("whatsapp_status") if data.get("whatsapp_status") is not None else data.get("consent_status")
    if pref_value is None or str(pref_value).strip() == "":
        raise APIError("Missing required field(s): whatsapp_status (or consent_status).", 400)
    patient = update_patient_consent(
        hospital_id=g.hospital_id,
        patient_id=patient_id,
        consent_status=pref_value,
        reason=data.get("reason"),
        admin_id=g.current_admin["id"],
        source=(data.get("source") or "admin_ui").strip().lower(),
        actor_role=g.current_admin["role"],
    )
    log_admin_action(
        g.current_admin["id"],
        "patient.consent_updated",
        resource_type="patient",
        resource_id=patient_id,
        hospital_id=g.hospital_id,
        details={
            "new_status": patient["consent_status"],
            "whatsapp_status": patient["whatsapp_status"],
            "hospital_id": g.hospital_id,
        },
    )
    return jsonify({"message": f"WhatsApp status updated to {patient['whatsapp_status']}.", "patient": patient}), 200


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
        "full_name,phone_number,email,date_of_birth,age,gender,patient_code,preferred_language,department,category,tags,consent_status,notes\n"
        "Aarav Sharma,+919876543210,aarav@example.com,1988-05-14,38,male,PAT-1001,en,Cardiology,outpatient,outpatient;annual-checkup,pending,Prefers morning reminders\n"
        "Priya Nair,+919123456780,priya@example.com,,31,female,PAT-1002,en,Pediatrics,preventive,vaccination,opted_in,\n"
    )
    return Response(
        csv_sample,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=patient_contacts_template.csv"},
    )


@patient_bp.route("/import-csv", methods=["POST"])
@require_hospital_access(roles=["admin", "campaign_manager"])
def upload_patients_csv():
    """Validate and bulk import patient contacts from a CSV file with optional column mapping."""
    uploaded = request.files.get("file")
    if not uploaded or not uploaded.filename:
        raise APIError("Please upload a CSV file in the 'file' form field.", 400)
    if not uploaded.filename.lower().endswith(".csv"):
        raise APIError("Only .csv files are accepted.", 400)

    file_bytes = uploaded.read()
    if not file_bytes:
        raise APIError("Uploaded CSV file is empty.", 400)

    column_mapping = None
    raw_map = request.form.get("column_mapping")
    if raw_map:
        try:
            column_mapping = json.loads(raw_map)
        except json.JSONDecodeError as exc:
            raise APIError("column_mapping must be valid JSON.", 400) from exc

    duplicate_mode = (request.form.get("duplicate_mode") or "skip").strip().lower()
    summary = import_patients_from_csv(
        hospital_id=g.hospital_id,
        file_bytes=file_bytes,
        admin_id=g.current_admin["id"],
        duplicate_mode=duplicate_mode,
        actor_role=g.current_admin["role"],
        column_mapping=column_mapping,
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
