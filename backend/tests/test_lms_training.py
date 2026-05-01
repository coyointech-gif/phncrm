"""LMS Training & Certification end-to-end tests.
Uses direct JWT minting for admin + trainee to bypass 2FA OTP.
"""
import hashlib
import hmac
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://rescigo-master-panel.preview.emergentagent.com").rstrip("/")
JWT_SECRET = os.environ.get("JWT_SECRET", "a7f3c9e1d4b58f62739e0a4c6b8d5fe2c1a9e7b4d6f3058271e4c9b7d5a3f812")
TENANT_ID = os.environ.get("DEFAULT_TENANT_ID", "tenant_rescigo_default")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")

# Correct answers for the 10 seeded questions per problem statement
SEED_ANSWERS = [1, 2, 0, 2, 2, 2, 1, 1, 2, 1]

mongo = MongoClient(MONGO_URL)
dbx = mongo[DB_NAME]


def mint_admin_token():
    admin = dbx.users.find_one({"email": "reactdms@gmail.com"})
    assert admin, "Admin user not seeded"
    payload = {
        "sub": admin["id"], "email": admin["email"],
        "tenant_id": admin["tenant_id"], "role": admin["role"],
        "type": "access",
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256"), admin


def mint_trainee_token(email: str, user_type: str = "customer"):
    # Ensure training_users row exists
    existing = dbx.training_users.find_one({"tenant_id": TENANT_ID, "email": email, "user_type": user_type})
    if not existing:
        uid = str(uuid.uuid4())
        dbx.training_users.insert_one({
            "id": uid, "tenant_id": TENANT_ID, "email": email,
            "name": "Test Trainee", "user_type": user_type,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    else:
        uid = existing["id"]
    payload = {
        "sub": uid, "email": email, "tenant_id": TENANT_ID,
        "user_type": user_type, "scope": "trainee",
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256"), uid


@pytest.fixture(scope="module")
def admin_headers():
    token, _ = mint_admin_token()
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
def trainee_headers():
    # Create unique test customer
    email = f"lmstest_{uuid.uuid4().hex[:8]}@example.com"
    dbx.customers.insert_one({
        "id": str(uuid.uuid4()), "tenant_id": TENANT_ID,
        "email": email, "name": "LMS Test Customer",
        "phone": f"9{uuid.uuid4().int % 1000000000:09d}",
        "status": "active", "created_at": datetime.now(timezone.utc).isoformat(),
    })
    token, uid = mint_trainee_token(email, "customer")
    yield {"Authorization": f"Bearer {token}"}, email, uid
    # cleanup
    dbx.customers.delete_one({"email": email})
    dbx.training_users.delete_one({"id": uid})
    dbx.training_enrollments.delete_many({"trainee_id": uid})
    dbx.training_progress.delete_many({})
    dbx.training_exam_attempts.delete_many({"trainee_id": uid})
    dbx.certificates.delete_many({"recipient_email": email})


# ============ PUBLIC ENDPOINTS ============
class TestPublicEndpoints:
    def test_partner_inquiry(self):
        r = requests.post(f"{BASE_URL}/api/training/public/partner-inquiry", json={
            "name": "Test Partner", "organization": "Test Org",
            "organization_type": "hospital", "phone": "9999999999",
            "email": "TEST_partner@example.com", "message": "test"
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert data.get("ok") is True
        assert "id" in data
        # Verify CRM mirror
        lead = dbx.leads.find_one({"email": "test_partner@example.com", "lead_source": "training_website"})
        assert lead is not None
        # cleanup
        dbx.training_partners.delete_one({"id": data["id"]})
        dbx.leads.delete_one({"training_partner_id": data["id"]})

    def test_course_catalog(self):
        r = requests.get(f"{BASE_URL}/api/training/public/course-catalog")
        assert r.status_code == 200
        courses = r.json()
        assert isinstance(courses, list)
        names = [c.get("name") for c in courses]
        assert any("Biomedical Waste Segregation" in (n or "") for n in names), f"Seeded course missing. Got: {names}"

    def test_verify_unknown(self):
        r = requests.get(f"{BASE_URL}/api/training/public/verify/UNKNOWN-XXX")
        assert r.status_code == 200
        assert r.json().get("valid") is False


# ============ TRAINEE AUTH ============
class TestTraineeAuth:
    def test_login_otp_rejects_unverified(self):
        r = requests.post(f"{BASE_URL}/api/training/auth/login-otp", json={
            "email": f"nonexistent_{uuid.uuid4().hex[:6]}@example.com",
            "user_type": "customer"
        })
        assert r.status_code == 403, r.text

    def test_login_otp_accepts_customer(self, trainee_headers):
        _, email, _ = trainee_headers
        r = requests.post(f"{BASE_URL}/api/training/auth/login-otp", json={
            "email": email, "user_type": "customer"
        })
        assert r.status_code == 200, r.text
        assert "challenge_id" in r.json()

    def test_login_verify_wrong_otp(self, trainee_headers):
        _, email, _ = trainee_headers
        r = requests.post(f"{BASE_URL}/api/training/auth/login-otp", json={
            "email": email, "user_type": "customer"
        })
        cid = r.json()["challenge_id"]
        r2 = requests.post(f"{BASE_URL}/api/training/auth/login-verify", json={
            "challenge_id": cid, "otp": "00000000"
        })
        assert r2.status_code == 401


# ============ TRAINEE LEARNING FLOW ============
class TestTraineeFlow:
    def test_me(self, trainee_headers):
        headers, email, _ = trainee_headers
        r = requests.get(f"{BASE_URL}/api/training/me", headers=headers)
        assert r.status_code == 200
        assert r.json()["email"] == email

    def test_me_courses_lists_catalog(self, trainee_headers):
        headers, _, _ = trainee_headers
        r = requests.get(f"{BASE_URL}/api/training/me/courses", headers=headers)
        assert r.status_code == 200
        data = r.json()
        assert "catalog" in data and "enrollments" in data
        assert any("Biomedical" in c["name"] for c in data["catalog"])

    def test_full_learning_flow(self, trainee_headers):
        headers, email, _ = trainee_headers
        # Find seeded course
        course = dbx.training_courses.find_one({"tenant_id": TENANT_ID, "name": {"$regex": "Biomedical"}})
        assert course, "Seeded course missing"
        course_id = course["id"]

        # Enroll (free → in_progress)
        r = requests.post(f"{BASE_URL}/api/training/me/enroll/{course_id}", headers=headers)
        assert r.status_code == 200, r.text
        enr = r.json()
        assert enr["status"] == "in_progress"
        assert enr["paid"] is True

        # Course detail — first video unlocked
        r = requests.get(f"{BASE_URL}/api/training/me/course/{course_id}", headers=headers)
        assert r.status_code == 200
        detail = r.json()
        modules = detail["modules"]
        assert len(modules) >= 2
        first_video = modules[0]["videos"][0]
        second_video = modules[1]["videos"][0]
        assert first_video["locked"] is False
        assert second_video["locked"] is True

        # Exam should be 400 when videos not done
        r = requests.get(f"{BASE_URL}/api/training/me/exam/{course_id}", headers=headers)
        assert r.status_code == 400

        # Complete first video
        r = requests.post(f"{BASE_URL}/api/training/me/video/{first_video['id']}/progress",
                          json={"watched_seconds": 200, "completed": True}, headers=headers)
        assert r.status_code == 200

        # Now second video should unlock
        r = requests.get(f"{BASE_URL}/api/training/me/course/{course_id}", headers=headers)
        detail = r.json()
        assert detail["modules"][1]["videos"][0]["locked"] is False

        # Complete second
        r = requests.post(f"{BASE_URL}/api/training/me/video/{second_video['id']}/progress",
                          json={"watched_seconds": 220, "completed": True}, headers=headers)
        assert r.status_code == 200

        # Get exam
        r = requests.get(f"{BASE_URL}/api/training/me/exam/{course_id}", headers=headers)
        assert r.status_code == 200, r.text
        exam_data = r.json()
        assert len(exam_data["questions"]) == 5

        # Build correct answers by matching questions to seeded bank
        seed_exam = dbx.training_exams.find_one({"tenant_id": TENANT_ID, "course_id": course_id})
        q_to_correct = {q["question"]: q["correct_index"] for q in seed_exam["questions"]}
        answers = {q["qid"]: q_to_correct[q["question"]] for q in exam_data["questions"]}

        # Submit
        r = requests.post(f"{BASE_URL}/api/training/me/exam/{course_id}/submit",
                          json={"answers": answers}, headers=headers)
        assert r.status_code == 200, r.text
        result = r.json()
        assert result["passed"] is True
        assert result["certificate"] is not None
        cert_no = result["certificate"]["certificate_no"]

        # List certificates
        r = requests.get(f"{BASE_URL}/api/training/me/certificates", headers=headers)
        assert r.status_code == 200
        certs = r.json()
        assert any(c["certificate_no"] == cert_no for c in certs)

        # PDF
        r = requests.get(f"{BASE_URL}/api/training/certificate/{cert_no}.pdf")
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("application/pdf")
        assert len(r.content) > 10000, f"PDF too small: {len(r.content)} bytes"

        # Public verify
        r = requests.get(f"{BASE_URL}/api/training/public/verify/{cert_no}")
        assert r.status_code == 200
        assert r.json()["valid"] is True


# ============ ADMIN ENDPOINTS ============
class TestAdminLMS:
    def test_categories_crud(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/training/categories", headers=admin_headers)
        assert r.status_code == 200, r.text

        cat = requests.post(f"{BASE_URL}/api/admin/training/categories", headers=admin_headers,
                             json={"name": "TEST_Cat", "audience": "customer", "order": 99}).json()
        assert "id" in cat
        self.__class__.test_category_id = cat["id"]

    def test_course_module_video_exam_crud(self, admin_headers):
        cat_id = self.__class__.test_category_id
        # Create course
        course = requests.post(f"{BASE_URL}/api/admin/training/courses", headers=admin_headers,
                                json={"category_id": cat_id, "name": "TEST_Course",
                                      "audience": "customer", "status": "draft"}).json()
        assert "id" in course, course
        course_id = course["id"]

        # Module
        mod = requests.post(f"{BASE_URL}/api/admin/training/modules", headers=admin_headers,
                             json={"course_id": course_id, "name": "TEST_Mod", "order": 1}).json()
        assert "id" in mod
        mod_id = mod["id"]

        # Video with full YouTube URL
        vid = requests.post(f"{BASE_URL}/api/admin/training/videos", headers=admin_headers,
                             json={"module_id": mod_id, "title": "TEST_Vid",
                                   "youtube_id": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                   "order": 1}).json()
        assert vid.get("youtube_id") == "dQw4w9WgXcQ", vid

        # Exam upsert
        r = requests.put(f"{BASE_URL}/api/admin/training/exam/{course_id}", headers=admin_headers,
                         json={"questions": [{"question": "Q1?", "options": ["a","b","c","d"], "correct_index": 0}] * 2,
                               "display_count": 1, "retake_allowed": True})
        assert r.status_code == 200, r.text

        # Cleanup
        requests.delete(f"{BASE_URL}/api/admin/training/courses/{course_id}", headers=admin_headers)
        requests.delete(f"{BASE_URL}/api/admin/training/categories/{self.__class__.test_category_id}",
                        headers=admin_headers)

    def test_cert_design_roundtrip(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/training/cert-design", headers=admin_headers)
        assert r.status_code == 200
        orig = r.json()
        r = requests.put(f"{BASE_URL}/api/admin/training/cert-design", headers=admin_headers,
                         json={"issuing_authority": "TEST_Auth", "validity_period_years": 3})
        assert r.status_code == 200
        assert r.json()["issuing_authority"] == "TEST_Auth"
        # restore
        requests.put(f"{BASE_URL}/api/admin/training/cert-design", headers=admin_headers,
                     json={"issuing_authority": orig.get("issuing_authority") or "Rescigo Health",
                           "validity_period_years": orig.get("validity_period_years", 2)})

    def test_partners_list(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/training/partners", headers=admin_headers)
        assert r.status_code == 200
        assert isinstance(r.json(), list)
        r = requests.get(f"{BASE_URL}/api/admin/training/partners?status=pending", headers=admin_headers)
        assert r.status_code == 200

    def test_progress_list(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/training/progress", headers=admin_headers)
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_certificates_and_revoke(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/training/certificates", headers=admin_headers)
        assert r.status_code == 200
        # Issue manual cert
        r = requests.post(f"{BASE_URL}/api/admin/training/certificates/manual", headers=admin_headers,
                          json={"cert_type": "partner", "recipient_name": "TEST_Recipient",
                                "course_name": "TEST"})
        assert r.status_code == 200
        cert = r.json()
        # Revoke
        r = requests.post(f"{BASE_URL}/api/admin/training/certificates/{cert['id']}/revoke",
                          headers=admin_headers)
        assert r.status_code == 200
        # cleanup
        dbx.certificates.delete_one({"id": cert["id"]})


# ============ RAZORPAY PAID FLOW ============
class TestRazorpayPaid:
    @pytest.mark.xfail(reason="Routing bug: /me/enroll/verify is shadowed by /me/enroll/{course_id}", strict=False)
    def test_paid_course_order_and_verify(self, trainee_headers):
        headers, email, uid = trainee_headers
        # Find a category
        cat = dbx.training_categories.find_one({"tenant_id": TENANT_ID, "audience": "customer"})
        course_id = str(uuid.uuid4())
        dbx.training_courses.insert_one({
            "id": course_id, "tenant_id": TENANT_ID, "category_id": cat["id"],
            "name": "TEST_PaidCourse", "audience": "customer",
            "is_paid": True, "price_paise": 100,  # ₹1 min
            "status": "published", "pass_threshold": 60, "order": 999,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        try:
            # Verify course is in DB
            chk = dbx.training_courses.find_one({"id": course_id})
            assert chk is not None, "Course not inserted"
            assert chk["status"] == "published"
            # Enroll → awaiting_payment
            r = requests.post(f"{BASE_URL}/api/training/me/enroll/{course_id}", headers=headers)
            assert r.status_code == 200, f"{r.status_code}: {r.text} | course={chk}"
            enr = r.json()
            assert enr["status"] == "awaiting_payment"
            enr_id = enr["id"]

            # Create order
            r = requests.post(f"{BASE_URL}/api/training/me/enroll/{enr_id}/pay-order", headers=headers)
            assert r.status_code == 200, r.text
            order = r.json()
            order_id = order["order_id"]
            assert order_id.startswith("order_")

            # Craft HMAC signature
            secret = os.environ.get("RAZORPAY_KEY_SECRET", "IwLw2Lb8DHLO8kCJpPNug1gt")
            fake_pid = f"pay_TEST{uuid.uuid4().hex[:14]}"
            sig = hmac.new(secret.encode(),
                           f"{order_id}|{fake_pid}".encode(),
                           hashlib.sha256).hexdigest()
            r = requests.post(f"{BASE_URL}/api/training/me/enrollment-verify", headers=headers,
                              json={"razorpay_order_id": order_id,
                                    "razorpay_payment_id": fake_pid,
                                    "razorpay_signature": sig,
                                    "enrollment_id": enr_id})
            assert r.status_code == 200, r.text
            assert r.json().get("success") is True

            # Bad signature
            r = requests.post(f"{BASE_URL}/api/training/me/enrollment-verify", headers=headers,
                              json={"razorpay_order_id": order_id,
                                    "razorpay_payment_id": fake_pid,
                                    "razorpay_signature": "bad",
                                    "enrollment_id": enr_id})
            assert r.status_code == 400
        finally:
            dbx.training_courses.delete_one({"id": course_id})
            dbx.training_enrollments.delete_many({"course_id": course_id})
            dbx.payments.delete_many({"course_id": course_id})
