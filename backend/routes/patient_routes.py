from flask import Blueprint, Response, g, jsonify, request

from services.auth_service import require_auth
from services.errors import APIError
from services.patient_service import (
    create_patient,
    delete_patient,
    get_patient_by_id,
    import_patients_from_csv,
    list_patients,
    update_patient,
    update_patient_consent,
)
from services.validation import parse_pagination, validate_required_fields

patient_bp = Blueprint("patients", __name__, url_prefix="/api/patients")


@patient_bp.route("", methods=["GET"])
@require_auth()
def get_patients():
    """List patient contacts with search, department, and consent filters."""
    page, limit, offset = parse_pagination(request.args)
    result = list_patients(
        search=request.args.get("search"),
        department=request.args.get("department"),
        consent_status=request.args.get("consent_status"),
        page=page,
        limit=limit,
        offset=offset,
    )
    return jsonify(result), 200


@patient_bp.route("", methods=["POST"])
@require_auth()
def add_patient():
    """Create a new patient contact."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["full_name", "phone_number"])
    patient = create_patient(data, admin_id=g.current_admin["id"])
    return jsonify({"message": "Patient contact created.", "patient": patient}), 201


@patient_bp.route("/<int:patient_id>", methods=["GET"])
@require_auth()
def get_patient(patient_id):
    """Fetch a single patient contact with consent audit history."""
    patient = get_patient_by_id(patient_id)
    return jsonify({"patient": patient}), 200


@patient_bp.route("/<int:patient_id>", methods=["PUT"])
@require_auth()
def edit_patient(patient_id):
    """Update a patient contact."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise APIError("Request body must be a valid JSON object.", 400)
    patient = update_patient(patient_id, data, admin_id=g.current_admin["id"])
    return jsonify({"message": "Patient contact updated.", "patient": patient}), 200


@patient_bp.route("/<int:patient_id>/consent", methods=["PATCH"])
@require_auth()
def patch_consent(patient_id):
    """Update patient opt-in / opt-out consent status."""
    data = request.get_json(silent=True)
    validate_required_fields(data, ["consent_status"])
    patient = update_patient_consent(
        patient_id=patient_id,
        consent_status=data["consent_status"],
        reason=data.get("reason"),
        admin_id=g.current_admin["id"],
    )
    return jsonify({"message": "Patient consent updated.", "patient": patient}), 200


@patient_bp.route("/<int:patient_id>", methods=["DELETE"])
@require_auth(roles=["super_admin", "admin"])
def remove_patient(patient_id):
    """Delete a patient contact."""
    delete_patient(patient_id)
    return jsonify({"message": "Patient contact deleted."}), 200


@patient_bp.route("/csv-template", methods=["GET"])
@require_auth()
def download_csv_template():
    """Return a downloadable sample CSV template for patient contact imports."""
    csv_sample = (
        "full_name,phone_number,patient_code,preferred_language,department,tags,consent_status,notes\n"
        "Aarav Sharma,+919876543210,PAT-1001,en,Cardiology,outpatient;annual-checkup,opted_in,Prefers morning reminders\n"
        "Priya Nair,+919123456780,PAT-1002,en,Pediatrics,vaccination,opted_in,\n"
    )
    return Response(
        csv_sample,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=patient_contacts_template.csv"},
    )


@patient_bp.route("/import-csv", methods=["POST"])
@require_auth()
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
        file_bytes=file_bytes,
        admin_id=g.current_admin["id"],
        duplicate_mode=duplicate_mode,
    )
    return jsonify({"message": "CSV import processed.", "summary": summary}), 200
