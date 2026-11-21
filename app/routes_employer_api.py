# ============================================================
# Employer API Key Management
# ============================================================

@router.post("/api/employer/api-keys")
async def api_create_employer_api_key(request: Request):
    """Create a new API key for employer job submission."""
    body = await request.json()
    name = body.get("name", "").strip()
    company_id = body.get("company_id")
    rate_limit = int(body.get("rate_limit", 100))
    expires_at = body.get("expires_at", "")

    if not name:
        return JSONResponse({"success": False, "message": "API key name is required"}, status_code=400)

    import hashlib, uuid, secrets
    raw_key = f"hireco_{uuid.uuid4().hex[:16]}"
    key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
    key_prefix = raw_key[:8]

    api_key_id = db.add_employer_api_key(
        company_id=company_id,
        name=name,
        key_hash=key_hash,
        key_prefix=key_prefix,
        rate_limit=rate_limit,
        expires_at=expires_at or None,
    )

    return JSONResponse({
        "success": True,
        "api_key": raw_key,
        "key_prefix": key_prefix,
        "key_id": api_key_id,
        "message": "Save this key securely - it cannot be retrieved again",
    })


@router.get("/api/employer/api-keys")
async def api_list_employer_api_keys(request: Request):
    """List all API keys for the authenticated employer."""
    employer_id = int(request.query_params.get("employer_id", 0))
    with _LOCK:
        conn = db._connect()
        try:
            rows = conn.execute("""SELECT * FROM employer_api_keys
               WHERE company_id = ? AND is_active = 1 ORDER BY created_at DESC""",
                               (employer_id,)).fetchall()
            return JSONResponse({"success": True, "api_keys": [dict(r) for r in rows]})
        finally:
            conn.close()


@router.delete("/api/employer/api-keys/{key_id}")
async def api_revoke_employer_api_key(key_id: str, request: Request):
    """Revoke an API key."""
    with _LOCK:
        conn = db._connect()
        try:
            row = conn.execute("SELECT key_hash FROM employer_api_keys WHERE id = ?", (key_id,)).fetchone()
            if not row:
                return JSONResponse({"success": False, "message": "API key not found"}, status_code=404)
            db.revoke_api_key(row["key_hash"])
            return JSONResponse({"success": True, "message": "API key revoked"})
        finally:
            conn.close()


# Employer Consent Management

@router.post("/api/employer/consent")
async def api_record_consent(request: Request):
    """Record employer consent for job aggregation."""
    body = await request.json()
    company_name = body.get("company_name", "").strip()
    company_domain = body.get("company_domain", "").strip()
    contact_email = body.get("contact_email", "").strip()
    consent_type = body.get("consent_type", "explicit").strip()
    source_url = body.get("source_url", "").strip()
    allowed_sources = body.get("allowed_sources", "")
    notes = body.get("notes", "")
    company_id = body.get("company_id")

    if not company_name or not company_domain or not contact_email or not source_url:
        return JSONResponse({"success": False, "message": "Missing required fields"}, status_code=400)

    consent_id = db.add_employer_consent(
        company_name=company_name,
        company_domain=company_domain,
        contact_email=contact_email,
        consent_type=consent_type,
        source_url=source_url,
        allowed_sources=allowed_sources,
        notes=notes,
        company_id=company_id,
    )

    return JSONResponse({
        "success": True,
        "consent_id": consent_id,
        "message": "Consent recorded successfully",
    })


@router.get("/api/employer/consent/{company_domain}")
async def api_get_consent(company_domain: str):
    """Check consent status for a company domain."""
    consent = db.get_employer_consent(company_domain)
    if not consent:
        return JSONResponse({
            "success": True,
            "consented": False,
            "message": "No consent on file for this domain",
        })
    return JSONResponse({
        "success": True,
        "consented": True,
        "consent": consent,
    })


# Employer Removal Request Management

@router.post("/api/employer/removal-request")
async def api_create_removal_request(request: Request):
    """Submit a removal request (right to be forgotten / opt-out)."""
    body = await request.json()
    company_name = body.get("company_name", "").strip()
    company_domain = body.get("company_domain", "").strip()
    contact_email = body.get("contact_email", "").strip()
    job_uid = body.get("job_uid", "").strip()
    request_type = body.get("request_type", "remove_job").strip()
    reason = body.get("reason", "").strip()

    if not company_name or not company_domain or not contact_email or not request_type:
        return JSONResponse({"success": False, "message": "Missing required fields"}, status_code=400)

    if request_type not in ("remove_job", "remove_all", "pause", "resume"):
        return JSONResponse({"success": False, "message": "Invalid request type"}, status_code=400)

    request_id = db.add_removal_request(
        company_name=company_name,
        company_domain=company_domain,
        contact_email=contact_email,
        job_uid=job_uid,
        request_type=request_type,
        reason=reason,
    )

    return JSONResponse({
        "success": True,
        "request_id": request_id,
        "message": "Removal request submitted successfully",
    })


@router.get("/api/employer/removal-requests")
async def api_list_removal_requests(request: Request):
    """List all pending removal requests (admin only)."""
    requests = db.get_pending_removal_requests()
    return JSONResponse({
        "success": True,
        "requests": requests,
    })


@router.post("/api/employer/removal-requests/{request_id}/process")
async def api_process_removal_request(request_id: str, request: Request):
    """Process a removal request (approve/reject). Admin only."""
    body = await request.json()
    status = body.get("status", "").strip()
    processed_by = body.get("processed_by", "admin").strip()

    if status not in ("processed", "rejected"):
        return JSONResponse({"success": False, "message": "Invalid status"}, status_code=400)

    ok = db.process_removal_request(request_id, status, processed_by)
    if not ok:
        return JSONResponse({"success": False, "message": "Request not found or already processed"}, status_code=404)

    if status == "processed":
        db.apply_removal_request(request_id)

    return JSONResponse({"success": True, "message": f"Removal request {status}"})
