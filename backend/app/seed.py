from datetime import datetime, timedelta, timezone
from app.core.audit import utc_now_iso
from app.core.database import get_db
from app.core.security import get_password_hash


async def seed_demo_data() -> None:
    db = get_db()
    existing_users = await db["users"].count_documents({})
    if existing_users > 0:
        return

    now = datetime.now(timezone.utc)
    def d_str(days_offset: int = 0) -> str:
        return (now + timedelta(days=days_offset)).date().isoformat()

    demo_pw = get_password_hash("Demo@123")

    # 1. Departments
    departments = [
        {"id": "DEP-SCI", "code": "SCI", "name": "Science & Laboratories", "hod_user_id": "USR-HOD", "hod_name": "Dr. Meera Iyer", "cost_center": "CC-101", "is_active": True, "is_demo": True},
        {"id": "DEP-IT", "code": "IT", "name": "IT & Digital Learning", "hod_user_id": "USR-EVAL", "hod_name": "Arjun Nair", "cost_center": "CC-102", "is_active": True, "is_demo": True},
        {"id": "DEP-ADM", "code": "ADM", "name": "General Administration", "hod_user_id": "USR-ADM", "hod_name": "Kavita Deshmukh", "cost_center": "CC-103", "is_active": True, "is_demo": True},
        {"id": "DEP-SPT", "code": "SPT", "name": "Sports & Athletics", "hod_user_id": "USR-HOD", "hod_name": "Dr. Meera Iyer", "cost_center": "CC-104", "is_active": True, "is_demo": True},
        {"id": "DEP-FAC", "code": "FAC", "name": "Facilities & Maintenance", "hod_user_id": "USR-CTR", "hod_name": "Rohan Kulkarni", "cost_center": "CC-105", "is_active": True, "is_demo": True},
    ]
    await db["departments"].insert_many(departments)

    # 2. All 11 RBAC Demo Users
    users = [
        {"id": "USR-REQ", "full_name": "Ananya Sharma", "email": "requester@prakriti.edu.in", "hashed_password": demo_pw, "role": "Requester", "roles": ["Requester"], "department_id": "DEP-SCI", "department_name": "Science & Laboratories", "designation": "Senior Science Teacher", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-HOD", "full_name": "Dr. Meera Iyer", "email": "hod@prakriti.edu.in", "hashed_password": demo_pw, "role": "Department Head (HOD)", "roles": ["Department Head (HOD)"], "department_id": "DEP-SCI", "department_name": "Science & Laboratories", "designation": "Head of Sciences", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-STR", "full_name": "Suresh Menon", "email": "store@prakriti.edu.in", "hashed_password": demo_pw, "role": "Store Manager", "roles": ["Store Manager"], "department_id": "DEP-ADM", "department_name": "General Administration", "designation": "Central Store In-Charge", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-PRC", "full_name": "Priya Verma", "email": "procurement@prakriti.edu.in", "hashed_password": demo_pw, "role": "Procurement Officer", "roles": ["Procurement Officer"], "department_id": "DEP-ADM", "department_name": "General Administration", "designation": "Procurement Lead", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-EVAL", "full_name": "Arjun Nair", "email": "evaluator@prakriti.edu.in", "hashed_password": demo_pw, "role": "Technical Evaluator", "roles": ["Technical Evaluator"], "department_id": "DEP-IT", "department_name": "IT & Digital Learning", "designation": "IT & Lab Technical Lead", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-FIN", "full_name": "Rajesh Gupta", "email": "finance@prakriti.edu.in", "hashed_password": demo_pw, "role": "Finance Officer", "roles": ["Finance Officer"], "department_id": "DEP-ADM", "department_name": "General Administration", "designation": "School Bursar / Finance Officer", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-PRN", "full_name": "Dr. Nandini Rao", "email": "principal@prakriti.edu.in", "hashed_password": demo_pw, "role": "Principal", "roles": ["Principal"], "department_id": "DEP-ADM", "department_name": "General Administration", "designation": "School Principal", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-MGT", "full_name": "Vikramaditya Singh", "email": "management@prakriti.edu.in", "hashed_password": demo_pw, "role": "Management/Admin", "roles": ["Management/Admin"], "department_id": "DEP-ADM", "department_name": "General Administration", "designation": "Director of Operations", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-AST", "full_name": "Deepak Joshi", "email": "assets@prakriti.edu.in", "hashed_password": demo_pw, "role": "Asset Manager", "roles": ["Asset Manager"], "department_id": "DEP-IT", "department_name": "IT & Digital Learning", "designation": "Campus Asset Coordinator", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-CTR", "full_name": "Rohan Kulkarni", "email": "contracts@prakriti.edu.in", "hashed_password": demo_pw, "role": "Contract Manager", "roles": ["Contract Manager"], "department_id": "DEP-FAC", "department_name": "Facilities & Maintenance", "designation": "Contracts & Facilities Lead", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
        {"id": "USR-ADM", "full_name": "Kavita Deshmukh", "email": "admin@prakriti.edu.in", "hashed_password": demo_pw, "role": "System Administrator", "roles": ["System Administrator"], "department_id": "DEP-ADM", "department_name": "General Administration", "designation": "ERP System Administrator", "is_active": True, "is_demo": True, "created_at": utc_now_iso()},
    ]
    await db["users"].insert_many(users)

    # 3. Configurable System Configurations (No hardcoded thresholds)
    configs = [
        {
            "key": "procurement_thresholds",
            "label": "Procurement Routing & Approval Thresholds (INR)",
            "value": {
                "direct_purchase_limit": 15000,
                "simple_enquiry_limit": 50000,
                "principal_approval_limit": 100000,
                "management_approval_limit": 250000,
                "min_quotes_simple": 3,
                "min_quotes_formal": 3,
            },
            "updated_at": utc_now_iso(),
            "updated_by": "System Seed (Demo)",
        },
        {
            "key": "invoice_matching_tolerances",
            "label": "Three-Way Match Tolerances",
            "value": {"price_tolerance_pct": 2.0, "qty_tolerance_pct": 0.0, "amount_tolerance_abs": 50.0},
            "updated_at": utc_now_iso(),
            "updated_by": "System Seed (Demo)",
        },
        {
            "key": "governance_policies",
            "label": "Governance, SoD & Anti-Splitting Policies",
            "value": {"strict_sod": True, "anti_splitting_window_days": 14, "capitalization_threshold": 10000, "default_gst_pct": 18.0},
            "updated_at": utc_now_iso(),
            "updated_by": "System Seed (Demo)",
        },
        {
            "key": "alert_lead_days",
            "label": "Alert & Expiry Warning Lead Days",
            "value": {"contract_expiry_warning_days": 60, "document_expiry_warning_days": 30, "rfq_deadline_warning_days": 3},
            "updated_at": utc_now_iso(),
            "updated_by": "System Seed (Demo)",
        },
    ]
    await db["system_configurations"].insert_many(configs)

    # 4. Store Locations
    stores = [
        {"id": "STR-CENTRAL", "code": "CENTRAL", "name": "Central Main Store", "store_type": "Central", "department_id": "DEP-ADM", "department_name": "General Administration", "location": "Admin Block Ground Floor", "manager_id": "USR-STR", "manager_name": "Suresh Menon", "is_active": True, "is_demo": True},
        {"id": "STR-SCI", "code": "SCI", "name": "Science Lab Sub-Store", "store_type": "Department", "department_id": "DEP-SCI", "department_name": "Science & Laboratories", "location": "Science Wing Room 104", "manager_id": "USR-STR", "manager_name": "Suresh Menon", "is_active": True, "is_demo": True},
        {"id": "STR-IT", "code": "IT", "name": "IT Hardware & AV Store", "store_type": "Department", "department_id": "DEP-IT", "department_name": "IT & Digital Learning", "location": "Smart Lab Floor 2", "manager_id": "USR-AST", "manager_name": "Deepak Joshi", "is_active": True, "is_demo": True},
    ]
    await db["store_locations"].insert_many(stores)

    # 5. Inventory Items (designed to showcase Scenario A, B, C & low-stock alerts!)
    items = [
        {
            "id": "ITM-00001", "item_code": "ITM-00001", "name": "Whiteboard Markers (Assorted)",
            "category": "Stationery & Classroom", "item_type": "Consumable", "unit_of_measurement": "Nos",
            "purchase_uom": "Box (10)", "uom_conversion_factor": 10.0, "reorder_level": 20.0, "min_stock": 10.0, "max_stock": 120.0,
            "suggested_reorder_qty": 60.0, "unit_cost": 35.0, "default_store_id": "STR-CENTRAL", "is_stockable": True,
            "store_balances": {"STR-CENTRAL": {"on_hand": 50.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0}},
            "on_hand_qty": 50.0, "reserved_qty": 0.0, "quarantine_qty": 0.0, "damaged_qty": 0.0, "available_qty": 50.0, "total_valuation": 1750.0, "is_active": True, "is_demo": True,
        },
        {
            "id": "ITM-00002", "item_code": "ITM-00002", "name": "Borosilicate Glass Beakers 250ml",
            "category": "Lab Equipment", "item_type": "Consumable", "unit_of_measurement": "Nos",
            "purchase_uom": "Nos", "uom_conversion_factor": 1.0, "reorder_level": 15.0, "min_stock": 10.0, "max_stock": 60.0,
            "suggested_reorder_qty": 30.0, "unit_cost": 180.0, "default_store_id": "STR-SCI", "is_stockable": True,
            "store_balances": {"STR-SCI": {"on_hand": 8.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0}},
            "on_hand_qty": 8.0, "reserved_qty": 0.0, "quarantine_qty": 0.0, "damaged_qty": 0.0, "available_qty": 8.0, "total_valuation": 1440.0, "is_active": True, "is_demo": True,
        },
        {
            "id": "ITM-00003", "item_code": "ITM-00003", "name": "Student Learning Laptop (i5/16GB/512GB)",
            "category": "IT Hardware", "item_type": "Capital Asset", "unit_of_measurement": "Nos",
            "purchase_uom": "Nos", "uom_conversion_factor": 1.0, "reorder_level": 2.0, "min_stock": 0.0, "max_stock": 20.0,
            "suggested_reorder_qty": 10.0, "unit_cost": 52000.0, "default_store_id": "STR-IT", "is_stockable": True,
            "store_balances": {"STR-IT": {"on_hand": 0.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0}},
            "on_hand_qty": 0.0, "reserved_qty": 0.0, "quarantine_qty": 0.0, "damaged_qty": 0.0, "available_qty": 0.0, "total_valuation": 0.0, "is_active": True, "is_demo": True,
        },
        {
            "id": "ITM-00004", "item_code": "ITM-00004", "name": "A4 Copier Paper 75 GSM",
            "category": "Stationery & Classroom", "item_type": "Consumable", "unit_of_measurement": "Ream",
            "purchase_uom": "Box (5 Reams)", "uom_conversion_factor": 5.0, "reorder_level": 25.0, "min_stock": 15.0, "max_stock": 150.0,
            "suggested_reorder_qty": 75.0, "unit_cost": 265.0, "default_store_id": "STR-CENTRAL", "is_stockable": True,
            "store_balances": {"STR-CENTRAL": {"on_hand": 14.0, "reserved": 2.0, "quarantine": 0.0, "damaged": 0.0}},
            "on_hand_qty": 14.0, "reserved_qty": 2.0, "quarantine_qty": 0.0, "damaged_qty": 0.0, "available_qty": 12.0, "total_valuation": 3710.0, "is_active": True, "is_demo": True,
        },
        {
            "id": "ITM-00005", "item_code": "ITM-00005", "name": "Digital Compound Microscope",
            "category": "Lab Equipment", "item_type": "Returnable", "unit_of_measurement": "Nos",
            "purchase_uom": "Nos", "uom_conversion_factor": 1.0, "reorder_level": 4.0, "min_stock": 2.0, "max_stock": 20.0,
            "suggested_reorder_qty": 6.0, "unit_cost": 14500.0, "default_store_id": "STR-SCI", "is_stockable": True,
            "store_balances": {"STR-SCI": {"on_hand": 6.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0}},
            "on_hand_qty": 6.0, "reserved_qty": 0.0, "quarantine_qty": 0.0, "damaged_qty": 0.0, "available_qty": 6.0, "total_valuation": 87000.0, "is_active": True, "is_demo": True,
        },
        {
            "id": "ITM-00006", "item_code": "ITM-00006", "name": "Classroom Interactive Projector 4000L",
            "category": "IT Hardware", "item_type": "Capital Asset", "unit_of_measurement": "Nos",
            "purchase_uom": "Nos", "uom_conversion_factor": 1.0, "reorder_level": 2.0, "min_stock": 1.0, "max_stock": 10.0,
            "suggested_reorder_qty": 4.0, "unit_cost": 46000.0, "default_store_id": "STR-IT", "is_stockable": True,
            "store_balances": {"STR-IT": {"on_hand": 2.0, "reserved": 0.0, "quarantine": 0.0, "damaged": 0.0}},
            "on_hand_qty": 2.0, "reserved_qty": 0.0, "quarantine_qty": 0.0, "damaged_qty": 0.0, "available_qty": 2.0, "total_valuation": 92000.0, "is_active": True, "is_demo": True,
        },
    ]
    await db["inventory_items"].insert_many(items)

    # 6. Budgets (distinguishing Approved, Reserved, Committed, Actual, Available)
    budgets = [
        {"id": "BUD-2026-0001", "budget_code": "BUD-2026-0001", "fiscal_year": "FY 2026-27", "department_id": "DEP-SCI", "department_name": "Science & Laboratories", "category": "Lab Equipment", "budget_head_name": "Science Lab Consumables & Glassware", "approved_budget": 350000.0, "reserved_budget": 24000.0, "committed_expenditure": 48000.0, "actual_expenditure": 82000.0, "available_budget": 196000.0, "utilization_pct": 44.0, "is_demo": True},
        {"id": "BUD-2026-0002", "budget_code": "BUD-2026-0002", "fiscal_year": "FY 2026-27", "department_id": "DEP-IT", "department_name": "IT & Digital Learning", "category": "IT Hardware", "budget_head_name": "Campus IT & Classroom Tech CapEx", "approved_budget": 1200000.0, "reserved_budget": 520000.0, "committed_expenditure": 184000.0, "actual_expenditure": 210000.0, "available_budget": 286000.0, "utilization_pct": 76.2, "is_demo": True},
        {"id": "BUD-2026-0003", "budget_code": "BUD-2026-0003", "fiscal_year": "FY 2026-27", "department_id": "DEP-ADM", "department_name": "General Administration", "category": "Stationery & Classroom", "budget_head_name": "School Stationery & Printing", "approved_budget": 180000.0, "reserved_budget": 0.0, "committed_expenditure": 15900.0, "actual_expenditure": 42000.0, "available_budget": 122100.0, "utilization_pct": 32.2, "is_demo": True},
        {"id": "BUD-2026-0004", "budget_code": "BUD-2026-0004", "fiscal_year": "FY 2026-27", "department_id": "DEP-FAC", "department_name": "Facilities & Maintenance", "category": "AMC & Facility Services", "budget_head_name": "Campus AMC, Security & Housekeeping", "approved_budget": 900000.0, "reserved_budget": 0.0, "committed_expenditure": 120000.0, "actual_expenditure": 360000.0, "available_budget": 420000.0, "utilization_pct": 53.3, "is_demo": True},
        {"id": "BUD-2026-0005", "budget_code": "BUD-2026-0005", "fiscal_year": "FY 2026-27", "department_id": "DEP-SPT", "department_name": "Sports & Athletics", "category": "Sports & Co-Curricular", "budget_head_name": "Sports Gear & Field Upkeep", "approved_budget": 220000.0, "reserved_budget": 0.0, "committed_expenditure": 0.0, "actual_expenditure": 35000.0, "available_budget": 185000.0, "utilization_pct": 15.9, "is_demo": True},
    ]
    await db["budgets"].insert_many(budgets)

    # 7. Vendors
    vendors = [
        {"id": "VEN-00001", "vendor_code": "VEN-00001", "company_name": "EduTech Solutions Pvt Ltd", "contact_person": "Siddharth Bose", "email": "sales@edutech.demo", "phone": "+91-9811001122", "address": "Sector 62, Noida, UP", "gst_number": "09AABCE1234F1Z5", "pan_number": "AABCE1234F", "categories": ["IT Hardware", "Software & Subscriptions"], "bank_details": {"account_name": "EduTech Solutions Pvt Ltd", "bank_name": "HDFC Bank", "account_number": "50200011223344", "ifsc_code": "HDFC0000123", "branch": "Noida Sec 62"}, "bank_history": [], "pending_bank_change": None, "documents": [{"name": "GST Certificate", "verified": True}, {"name": "Cancelled Cheque", "verified": True}], "verification_status": "Verified", "approval_status": "Approved", "avl_listed": True, "collusion_flags": [], "performance_metrics": {"total_orders": 6, "on_time_delivery_pct": 95.0, "quality_acceptance_pct": 98.5, "invoice_accuracy_pct": 96.0, "rating": 4.7, "complaints_count": 0}, "complaints": [], "onboarded_by_id": "USR-PRC", "onboarded_by_name": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True},
        {"id": "VEN-00002", "vendor_code": "VEN-00002", "company_name": "Apex Campus Systems", "contact_person": "Neha Kapoor", "email": "bids@apexcampus.demo", "phone": "+91-9811223344", "address": "Nehru Place, New Delhi", "gst_number": "07AABCA4567G1Z2", "pan_number": "AABCA4567G", "categories": ["IT Hardware", "AV Equipment"], "bank_details": {"account_name": "Apex Campus Systems", "bank_name": "ICICI Bank", "account_number": "00070500998811", "ifsc_code": "ICIC0000007", "branch": "Nehru Place"}, "bank_history": [], "pending_bank_change": None, "documents": [{"name": "GST Certificate", "verified": True}], "verification_status": "Verified", "approval_status": "Approved", "avl_listed": True, "collusion_flags": [], "performance_metrics": {"total_orders": 4, "on_time_delivery_pct": 88.0, "quality_acceptance_pct": 96.0, "invoice_accuracy_pct": 94.0, "rating": 4.3, "complaints_count": 0}, "complaints": [], "onboarded_by_id": "USR-PRC", "onboarded_by_name": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True},
        {"id": "VEN-00003", "vendor_code": "VEN-00003", "company_name": "Scientifica Lab Supplies", "contact_person": "Manoj Tiwari", "email": "orders@scientifica.demo", "phone": "+91-9871122334", "address": "Okhla Phase II, New Delhi", "gst_number": "07AABCS7788H1Z9", "pan_number": "AABCS7788H", "categories": ["Lab Equipment", "Stationery & Classroom"], "bank_details": {"account_name": "Scientifica Lab Supplies", "bank_name": "SBI", "account_number": "301122445566", "ifsc_code": "SBIN0001122", "branch": "Okhla"}, "bank_history": [], "pending_bank_change": None, "documents": [{"name": "GST Certificate", "verified": True}], "verification_status": "Verified", "approval_status": "Approved", "avl_listed": True, "collusion_flags": [], "performance_metrics": {"total_orders": 9, "on_time_delivery_pct": 92.0, "quality_acceptance_pct": 97.0, "invoice_accuracy_pct": 98.0, "rating": 4.6, "complaints_count": 0}, "complaints": [], "onboarded_by_id": "USR-PRC", "onboarded_by_name": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True},
        {"id": "VEN-00004", "vendor_code": "VEN-00004", "company_name": "Pragati Stationery & Paper Mart", "contact_person": "Ramesh Bansal", "email": "pragati@paper.demo", "phone": "+91-9810445566", "address": "Chawri Bazar, Delhi", "gst_number": "07AABCP9911K1Z1", "pan_number": "AABCP9911K", "categories": ["Stationery & Classroom"], "bank_details": {"account_name": "Pragati Stationery & Paper Mart", "bank_name": "Axis Bank", "account_number": "91802003344556", "ifsc_code": "UTIB0000101", "branch": "Chandni Chowk"}, "bank_history": [], "pending_bank_change": None, "documents": [{"name": "GST Certificate", "verified": True}], "verification_status": "Verified", "approval_status": "Approved", "avl_listed": True, "collusion_flags": [], "performance_metrics": {"total_orders": 12, "on_time_delivery_pct": 97.0, "quality_acceptance_pct": 99.0, "invoice_accuracy_pct": 99.0, "rating": 4.8, "complaints_count": 0}, "complaints": [], "onboarded_by_id": "USR-PRC", "onboarded_by_name": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True},
        {"id": "VEN-00005", "vendor_code": "VEN-00005", "company_name": "SafeGuard Facility & Security Services", "contact_person": "Col. R.S. Rawat", "email": "ops@safeguard.demo", "phone": "+91-9818776655", "address": "Sector 18, Gurugram", "gst_number": "06AABCS3322L1Z4", "pan_number": "AABCS3322L", "categories": ["AMC & Facility Services"], "bank_details": {"account_name": "SafeGuard Facility Services", "bank_name": "Kotak Mahindra", "account_number": "441122334455", "ifsc_code": "KKBK0000192", "branch": "Gurugram"}, "bank_history": [], "pending_bank_change": None, "documents": [{"name": "PSARA License", "verified": True}], "verification_status": "Verified", "approval_status": "Approved", "avl_listed": True, "collusion_flags": [], "performance_metrics": {"total_orders": 3, "on_time_delivery_pct": 94.0, "quality_acceptance_pct": 95.0, "invoice_accuracy_pct": 97.0, "rating": 4.5, "complaints_count": 0}, "complaints": [], "onboarded_by_id": "USR-CTR", "onboarded_by_name": "Rohan Kulkarni", "created_at": utc_now_iso(), "is_demo": True},
        {"id": "VEN-00006", "vendor_code": "VEN-00006", "company_name": "NextGen Classroom Hardware", "contact_person": "Amitabh Roy", "email": "amit@nextgen.demo", "phone": "+91-9910099100", "address": "Saket, New Delhi", "gst_number": "07AABCN1100P1Z8", "pan_number": "AABCN1100P", "categories": ["IT Hardware"], "bank_details": {"account_name": "NextGen Classroom Hardware", "bank_name": "Yes Bank", "account_number": "00148000012345", "ifsc_code": "YESB0000014", "branch": "Saket"}, "bank_history": [], "pending_bank_change": None, "documents": [], "verification_status": "Pending", "approval_status": "Potential", "avl_listed": False, "collusion_flags": [], "performance_metrics": {"total_orders": 0, "on_time_delivery_pct": 100.0, "quality_acceptance_pct": 100.0, "invoice_accuracy_pct": 100.0, "rating": 4.0, "complaints_count": 0}, "complaints": [], "onboarded_by_id": "USR-PRC", "onboarded_by_name": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True},
    ]
    await db["vendors"].insert_many(vendors)

    # 8. Requirements covering all 3 scenarios + pending review
    requirements = [
        {
            "id": "REQ-2026-00001", "requirement_number": "REQ-2026-00001",
            "requester_id": "USR-REQ", "requester_name": "Ananya Sharma",
            "department_id": "DEP-SCI", "department_name": "Science & Laboratories",
            "item_id": "ITM-00001", "item_name": "Whiteboard Markers (Assorted)",
            "category": "Stationery & Classroom", "item_type": "Consumable",
            "description": "Black, Blue, Red dry-erase markers for Senior Science classrooms",
            "quantity": 10.0, "unit_of_measurement": "Nos", "purpose": "Term 2 Classroom Teaching",
            "required_by_date": d_str(5), "priority": "Normal", "estimated_unit_cost": 35.0, "estimated_total_cost": 350.0,
            "preferred_store_id": "STR-CENTRAL", "is_planned": True, "status": "Stock Check",
            "issued_qty": 0.0, "reserved_qty": 0.0, "outstanding_qty": 10.0, "pr_linked_qty": 0.0, "pr_ids": [], "issue_ids": [],
            "timeline": [{"status": "Submitted", "actor": "Ananya Sharma", "timestamp": utc_now_iso(), "note": "Raised for classroom"}, {"status": "Stock Check", "actor": "Dr. Meera Iyer", "timestamp": utc_now_iso(), "note": "HOD Approved — Ready for Scenario A stock issue"}],
            "created_at": utc_now_iso(), "updated_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "REQ-2026-00002", "requirement_number": "REQ-2026-00002",
            "requester_id": "USR-REQ", "requester_name": "Ananya Sharma",
            "department_id": "DEP-SCI", "department_name": "Science & Laboratories",
            "item_id": "ITM-00002", "item_name": "Borosilicate Glass Beakers 250ml",
            "category": "Lab Equipment", "item_type": "Consumable",
            "description": "Graduated heat-resistant 250ml glass beakers for Chemistry practicals",
            "quantity": 20.0, "unit_of_measurement": "Nos", "purpose": "Grade 11-12 Chemistry Titration Lab",
            "required_by_date": d_str(10), "priority": "High", "estimated_unit_cost": 180.0, "estimated_total_cost": 3600.0,
            "preferred_store_id": "STR-SCI", "is_planned": False, "status": "Stock Check",
            "issued_qty": 0.0, "reserved_qty": 0.0, "outstanding_qty": 20.0, "pr_linked_qty": 0.0, "pr_ids": [], "issue_ids": [],
            "timeline": [{"status": "Submitted", "actor": "Ananya Sharma", "timestamp": utc_now_iso(), "note": "Lab batch requirement"}, {"status": "Stock Check", "actor": "Dr. Meera Iyer", "timestamp": utc_now_iso(), "note": "HOD Approved — 8 in stock (Scenario B partial check ready)"}],
            "created_at": utc_now_iso(), "updated_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "REQ-2026-00003", "requirement_number": "REQ-2026-00003",
            "requester_id": "USR-EVAL", "requester_name": "Arjun Nair",
            "department_id": "DEP-IT", "department_name": "IT & Digital Learning",
            "item_id": "ITM-00003", "item_name": "Student Learning Laptop (i5/16GB/512GB)",
            "category": "IT Hardware", "item_type": "Capital Asset",
            "description": "14-inch Intel i5 16GB RAM 512GB SSD laptops with 3-year onsite warranty",
            "quantity": 10.0, "unit_of_measurement": "Nos", "purpose": "AI & Coding Lab Expansion",
            "required_by_date": d_str(25), "priority": "High", "estimated_unit_cost": 52000.0, "estimated_total_cost": 520000.0,
            "preferred_store_id": "STR-IT", "is_planned": True, "app_reference_id": "APP-2026-0001", "status": "Procurement Required",
            "issued_qty": 0.0, "reserved_qty": 0.0, "outstanding_qty": 10.0, "pr_linked_qty": 10.0, "pr_ids": ["PR-2026-00001"], "issue_ids": [],
            "timeline": [{"status": "Submitted", "actor": "Arjun Nair", "timestamp": utc_now_iso(), "note": "AI Lab Laptops"}, {"status": "Procurement Required", "actor": "Suresh Menon", "timestamp": utc_now_iso(), "note": "Scenario C — 0 in stock, routed to PR-2026-00001"}],
            "created_at": utc_now_iso(), "updated_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "REQ-2026-00004", "requirement_number": "REQ-2026-00004",
            "requester_id": "USR-REQ", "requester_name": "Ananya Sharma",
            "department_id": "DEP-SCI", "department_name": "Science & Laboratories",
            "item_id": "ITM-00005", "item_name": "Digital Compound Microscope",
            "category": "Lab Equipment", "item_type": "Returnable",
            "description": "USB Digital Microscope for Biology practical demonstration",
            "quantity": 2.0, "unit_of_measurement": "Nos", "purpose": "Biology Exhibition Week",
            "required_by_date": d_str(7), "priority": "Normal", "estimated_unit_cost": 14500.0, "estimated_total_cost": 29000.0,
            "preferred_store_id": "STR-SCI", "is_planned": False, "status": "Submitted",
            "issued_qty": 0.0, "reserved_qty": 0.0, "outstanding_qty": 2.0, "pr_linked_qty": 0.0, "pr_ids": [], "issue_ids": [],
            "timeline": [{"status": "Submitted", "actor": "Ananya Sharma", "timestamp": utc_now_iso(), "note": "Pending HOD review"}],
            "created_at": utc_now_iso(), "updated_at": utc_now_iso(), "is_demo": True,
        },
    ]
    await db["requirements"].insert_many(requirements)

    # 9. Purchase Requisitions
    prs = [
        {
            "id": "PR-2026-00001", "pr_number": "PR-2026-00001", "pr_type": "From Requirement",
            "requirement_ids": ["REQ-2026-00003"], "department_id": "DEP-IT", "department_name": "IT & Digital Learning",
            "budget_id": "BUD-2026-0002", "budget_head_name": "Campus IT & Classroom Tech CapEx",
            "budget_available_at_creation": 806000.0, "budget_status": "Reserved", "budget_reserved": True,
            "procurement_category": "IT Hardware", "justification": "Approved Annual Plan expansion of Senior School AI & Coding Lab",
            "required_delivery_date": d_str(25), "is_emergency": False, "is_single_source": False, "is_planned": True, "app_reference_id": "APP-2026-0001",
            "items": [{"requirement_id": "REQ-2026-00003", "item_id": "ITM-00003", "item_name": "Student Learning Laptop (i5/16GB/512GB)", "category": "IT Hardware", "item_type": "Capital Asset", "quantity": 10.0, "unit_of_measurement": "Nos", "estimated_unit_price": 52000.0, "line_total": 520000.0}],
            "total_estimated_value": 520000.0, "procurement_route": "Capital Asset Procurement", "required_quotes": 3, "required_approver_role": "Management/Admin",
            "direct_purchase_eligible": False, "splitting_warning": None, "status": "RFQ Created",
            "created_by_id": "USR-PRC", "created_by_name": "Priya Verma", "approved_by": "Vikramaditya Singh", "approved_at": utc_now_iso(),
            "po_ids": [], "rfq_ids": ["RFQ-2026-00001"], "created_at": utc_now_iso(), "updated_at": utc_now_iso(), "is_demo": True,
            "timeline": [{"status": "Submitted", "actor": "Priya Verma", "timestamp": utc_now_iso(), "note": "Generated from REQ-2026-00003"}, {"status": "Approved", "actor": "Vikramaditya Singh", "timestamp": utc_now_iso(), "note": "Budget ₹5,20,000 reserved"}],
        },
        {
            "id": "PR-2026-00002", "pr_number": "PR-2026-00002", "pr_type": "Stock Replenishment",
            "requirement_ids": [], "department_id": "DEP-ADM", "department_name": "General Administration",
            "budget_id": "BUD-2026-0003", "budget_head_name": "School Stationery & Printing",
            "budget_available_at_creation": 122100.0, "budget_status": "Within Budget", "budget_reserved": False,
            "procurement_category": "Stationery & Classroom", "justification": "A4 Copier Paper inventory position dropped below reorder level (12 available vs 25 reorder)",
            "required_delivery_date": d_str(10), "is_emergency": False, "is_single_source": False, "is_planned": False,
            "items": [{"requirement_id": "", "item_id": "ITM-00004", "item_name": "A4 Copier Paper 75 GSM", "category": "Stationery & Classroom", "item_type": "Consumable", "quantity": 60.0, "unit_of_measurement": "Ream", "estimated_unit_price": 265.0, "line_total": 15900.0}],
            "total_estimated_value": 15900.0, "procurement_route": "Stock Replenishment", "required_quotes": 3, "required_approver_role": "Finance Officer",
            "direct_purchase_eligible": False, "splitting_warning": None, "status": "Submitted",
            "created_by_id": "USR-PRC", "created_by_name": "Priya Verma", "po_ids": [], "rfq_ids": [], "created_at": utc_now_iso(), "updated_at": utc_now_iso(), "is_demo": True,
            "timeline": [{"status": "Submitted", "actor": "Priya Verma", "timestamp": utc_now_iso(), "note": "Awaiting Finance Officer budget reservation & approval"}],
        },
    ]
    await db["purchase_requisitions"].insert_many(prs)

    # 10. Active RFQ + 3 Vendor Quotations for Comparative Statement Demo!
    rfqs = [
        {
            "id": "RFQ-2026-00001", "rfq_number": "RFQ-2026-00001",
            "title": "Supply of 10 Student Learning Laptops (i5/16GB/512GB)",
            "rfq_type": "Formal RFQ", "pr_ids": ["PR-2026-00001"], "departments": ["IT & Digital Learning"],
            "items": [{"pr_id": "PR-2026-00001", "item_id": "ITM-00003", "item_name": "Student Learning Laptop (i5/16GB/512GB)", "quantity": 10.0, "unit_of_measurement": "Nos"}],
            "invited_vendors": [
                {"vendor_id": "VEN-00001", "company_name": "EduTech Solutions Pvt Ltd", "email": "sales@edutech.demo"},
                {"vendor_id": "VEN-00002", "company_name": "Apex Campus Systems", "email": "bids@apexcampus.demo"},
                {"vendor_id": "VEN-00006", "company_name": "NextGen Classroom Hardware", "email": "amit@nextgen.demo"},
            ],
            "submission_deadline": d_str(4), "delivery_location": "Prakriti School IT Lab Floor 2",
            "payment_terms_expected": "Net 30 days after GRN & Technical Acceptance",
            "technical_specs": [
                {"spec": "Intel Core i5 13th Gen or equivalent, 16GB RAM, 512GB NVMe SSD", "requirement_type": "Mandatory"},
                {"spec": "Minimum 3-Year Onsite NBD OEM Warranty", "requirement_type": "Mandatory"},
                {"spec": "Weight <= 1.5 kg with spill-resistant keyboard", "requirement_type": "Desirable"},
            ],
            "clarifications": [], "status": "Comparative Statement Ready",
            "selected_quotation_id": None, "selected_vendor_id": None, "selected_vendor_name": None,
            "selection_status": "Pending", "created_by_id": "USR-PRC", "created_by_name": "Priya Verma",
            "created_at": utc_now_iso(), "updated_at": utc_now_iso(), "is_demo": True,
        }
    ]
    await db["rfqs"].insert_many(rfqs)

    quotations = [
        {
            "id": "QUO-2026-00001", "quotation_number": "QUO-2026-00001", "rfq_id": "RFQ-2026-00001",
            "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd", "version": 1, "quote_stage": "Initial", "is_latest": True,
            "quotation_date": d_str(-2), "valid_until": d_str(28),
            "items": [{"item_name": "Student Learning Laptop (i5/16GB/512GB)", "quantity": 10.0, "unit_price": 43500.0, "tax_pct": 18.0, "base_amount": 435000.0, "tax_amount": 78300.0, "line_total": 513300.0}],
            "subtotal_amount": 435000.0, "tax_amount": 78300.0, "freight_charges": 0.0, "installation_charges": 0.0, "other_charges": 0.0,
            "total_landed_cost": 513300.0, "delivery_days": 7, "warranty_terms": "3 Years Onsite OEM Warranty",
            "payment_terms": "Net 30 days after GRN", "technical_compliance": {"is_technically_compliant": True, "compliance_score": 98.0, "remarks": "Meets all mandatory & desirable specs", "evaluated_by": "Arjun Nair", "evaluated_at": utc_now_iso()},
            "is_technically_compliant": True, "negotiation_history": [], "status": "Submitted", "recorded_by": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "QUO-2026-00002", "quotation_number": "QUO-2026-00002", "rfq_id": "RFQ-2026-00001",
            "vendor_id": "VEN-00002", "vendor_name": "Apex Campus Systems", "version": 1, "quote_stage": "Initial", "is_latest": True,
            "quotation_date": d_str(-1), "valid_until": d_str(25),
            "items": [{"item_name": "Student Learning Laptop (i5/16GB/512GB)", "quantity": 10.0, "unit_price": 41800.0, "tax_pct": 18.0, "base_amount": 418000.0, "tax_amount": 75240.0, "line_total": 493240.0}],
            "subtotal_amount": 418000.0, "tax_amount": 75240.0, "freight_charges": 3500.0, "installation_charges": 2500.0, "other_charges": 0.0,
            "total_landed_cost": 499240.0, "delivery_days": 14, "warranty_terms": "2 Years Carry-In + 1 Year Parts",
            "payment_terms": "50% Advance, 50% on Delivery", "technical_compliance": {"is_technically_compliant": True, "compliance_score": 88.0, "remarks": "L1 price, but 14-day lead time & 50% advance requested", "evaluated_by": "Arjun Nair", "evaluated_at": utc_now_iso()},
            "is_technically_compliant": True, "negotiation_history": [], "status": "Submitted", "recorded_by": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "QUO-2026-00003", "quotation_number": "QUO-2026-00003", "rfq_id": "RFQ-2026-00001",
            "vendor_id": "VEN-00006", "vendor_name": "NextGen Classroom Hardware", "version": 1, "quote_stage": "Initial", "is_latest": True,
            "quotation_date": d_str(-1), "valid_until": d_str(20),
            "items": [{"item_name": "Student Learning Laptop (i5/16GB/512GB)", "quantity": 10.0, "unit_price": 45000.0, "tax_pct": 18.0, "base_amount": 450000.0, "tax_amount": 81000.0, "line_total": 531000.0}],
            "subtotal_amount": 450000.0, "tax_amount": 81000.0, "freight_charges": 0.0, "installation_charges": 0.0, "other_charges": 0.0,
            "total_landed_cost": 531000.0, "delivery_days": 5, "warranty_terms": "3 Years Onsite",
            "payment_terms": "Net 30 days", "technical_compliance": {"is_technically_compliant": False, "compliance_score": 65.0, "remarks": "Quoted 8GB RAM instead of mandatory 16GB RAM", "evaluated_by": "Arjun Nair", "evaluated_at": utc_now_iso()},
            "is_technically_compliant": False, "negotiation_history": [], "status": "Submitted", "recorded_by": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True,
        },
    ]
    await db["quotations"].insert_many(quotations)

    # 11. Historical & Active Purchase Orders, GRNs, Invoices & Payments
    pos = [
        {
            "id": "PO-2026-00001", "po_number": "PO-2026-00001", "version": 1, "pr_ids": ["PR-HIST-1"], "rfq_id": "",
            "budget_id": "BUD-2026-0002", "department_name": "IT & Digital Learning",
            "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd",
            "po_date": d_str(-35), "delivery_location": "IT Lab Floor 2", "expected_delivery_date": d_str(-20),
            "payment_terms": "Net 30 days", "warranty_terms": "2 Years Onsite", "terms_and_conditions": "Standard terms",
            "items": [{"line_no": 1, "item_id": "ITM-00006", "item_name": "Classroom Interactive Projector 4000L", "item_type": "Capital Asset", "quantity": 4.0, "unit_of_measurement": "Nos", "unit_price": 38983.05, "tax_pct": 18.0, "base_amount": 155932.2, "tax_amount": 28067.8, "line_total": 184000.0, "received_qty": 4.0, "accepted_qty": 4.0}],
            "subtotal_amount": 155932.2, "tax_amount": 28067.8, "total_amount": 184000.0, "received_value": 184000.0, "invoiced_value": 184000.0, "paid_value": 184000.0,
            "status": "Closed", "budget_committed": True, "amendments": [], "version_history": [],
            "created_by_id": "USR-PRC", "created_by_name": "Priya Verma", "approved_by": "Dr. Nandini Rao", "created_at": utc_now_iso(), "is_demo": True,
            "timeline": [{"status": "Issued", "actor": "Dr. Nandini Rao", "timestamp": utc_now_iso(), "note": "Approved"}, {"status": "Closed", "actor": "Rajesh Gupta", "timestamp": utc_now_iso(), "note": "GRN accepted and invoice paid"}],
        },
        {
            "id": "PO-2026-00002", "po_number": "PO-2026-00002", "version": 1, "pr_ids": ["PR-HIST-2"], "rfq_id": "",
            "budget_id": "BUD-2026-0001", "department_name": "Science & Laboratories",
            "vendor_id": "VEN-00003", "vendor_name": "Scientifica Lab Supplies",
            "po_date": d_str(-10), "delivery_location": "Science Wing Room 104", "expected_delivery_date": d_str(3),
            "payment_terms": "Net 30 days", "warranty_terms": "1 Year", "terms_and_conditions": "Standard terms",
            "items": [{"line_no": 1, "item_id": "ITM-00005", "item_name": "Digital Compound Microscope", "item_type": "Returnable", "quantity": 4.0, "unit_of_measurement": "Nos", "unit_price": 10169.49, "tax_pct": 18.0, "base_amount": 40677.97, "tax_amount": 7322.03, "line_total": 48000.0, "received_qty": 2.0, "accepted_qty": 2.0}],
            "subtotal_amount": 40677.97, "tax_amount": 7322.03, "total_amount": 48000.0, "received_value": 24000.0, "invoiced_value": 0.0, "paid_value": 0.0,
            "status": "Partially Delivered", "budget_committed": True, "amendments": [], "version_history": [],
            "created_by_id": "USR-PRC", "created_by_name": "Priya Verma", "approved_by": "Rajesh Gupta", "created_at": utc_now_iso(), "is_demo": True,
            "timeline": [{"status": "Issued", "actor": "Rajesh Gupta", "timestamp": utc_now_iso(), "note": "Approved"}, {"status": "Partially Delivered", "actor": "Suresh Menon", "timestamp": utc_now_iso(), "note": "2 of 4 accepted via GRN-2026-00002"}],
        },
        {
            "id": "PO-2026-00003", "po_number": "PO-2026-00003", "version": 1, "pr_ids": ["PR-HIST-3"], "rfq_id": "",
            "budget_id": "BUD-2026-0003", "department_name": "General Administration",
            "vendor_id": "VEN-00004", "vendor_name": "Pragati Stationery & Paper Mart",
            "po_date": d_str(-4), "delivery_location": "Central Main Store", "expected_delivery_date": d_str(4),
            "payment_terms": "Net 15 days", "warranty_terms": "N/A", "terms_and_conditions": "Standard terms",
            "items": [{"line_no": 1, "item_id": "ITM-00004", "item_name": "A4 Copier Paper 75 GSM", "item_type": "Consumable", "quantity": 50.0, "unit_of_measurement": "Ream", "unit_price": 269.49, "tax_pct": 18.0, "base_amount": 13474.58, "tax_amount": 2425.42, "line_total": 15900.0, "received_qty": 0.0, "accepted_qty": 0.0}],
            "subtotal_amount": 13474.58, "tax_amount": 2425.42, "total_amount": 15900.0, "received_value": 0.0, "invoiced_value": 0.0, "paid_value": 0.0,
            "status": "Issued", "budget_committed": True, "amendments": [], "version_history": [],
            "created_by_id": "USR-PRC", "created_by_name": "Priya Verma", "approved_by": "Rajesh Gupta", "created_at": utc_now_iso(), "is_demo": True,
            "timeline": [{"status": "Issued", "actor": "Rajesh Gupta", "timestamp": utc_now_iso(), "note": "Ready for GRN upon delivery"}],
        },
    ]
    await db["purchase_orders"].insert_many(pos)

    grns = [
        {
            "id": "GRN-2026-00001", "grn_number": "GRN-2026-00001", "receipt_type": "Goods Receipt Note",
            "po_id": "PO-2026-00001", "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd",
            "received_date": d_str(-22), "store_id": "STR-IT", "challan_or_eway_bill": "DC-EDU-991",
            "items": [{"item_id": "ITM-00006", "item_name": "Classroom Interactive Projector 4000L", "item_type": "Capital Asset", "unit_of_measurement": "Nos", "ordered_qty": 4.0, "previously_received_qty": 0.0, "received_qty": 4.0, "accepted_qty": 4.0, "rejected_qty": 0.0, "damaged_qty": 0.0, "shortage_excess_qty": 0.0, "unit_price": 38983.05, "tax_pct": 18.0}],
            "status": "Accepted", "inspection": {"inspected_by_name": "Arjun Nair", "inspected_at": utc_now_iso(), "overall_remarks": "All 4 projectors tested & verified", "result": "Accepted"},
            "rtv_records": [], "received_by_id": "USR-STR", "received_by_name": "Suresh Menon", "created_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "GRN-2026-00002", "grn_number": "GRN-2026-00002", "receipt_type": "Goods Receipt Note",
            "po_id": "PO-2026-00002", "vendor_id": "VEN-00003", "vendor_name": "Scientifica Lab Supplies",
            "received_date": d_str(-3), "store_id": "STR-SCI", "challan_or_eway_bill": "DC-SCI-204",
            "items": [{"item_id": "ITM-00005", "item_name": "Digital Compound Microscope", "item_type": "Returnable", "unit_of_measurement": "Nos", "ordered_qty": 4.0, "previously_received_qty": 0.0, "received_qty": 3.0, "accepted_qty": 2.0, "rejected_qty": 1.0, "damaged_qty": 0.0, "shortage_excess_qty": -1.0, "unit_price": 10169.49, "tax_pct": 18.0}],
            "status": "Partially Accepted", "inspection": {"inspected_by_name": "Arjun Nair", "inspected_at": utc_now_iso(), "overall_remarks": "2 passed optical focus check; 1 had cracked lens (quarantined)", "result": "Partially Accepted"},
            "rtv_records": [], "received_by_id": "USR-STR", "received_by_name": "Suresh Menon", "created_at": utc_now_iso(), "is_demo": True,
        },
    ]
    await db["goods_receipts"].insert_many(grns)

    invoices = [
        {
            "id": "INV-2026-00001", "invoice_id": "INV-2026-00001", "vendor_invoice_number": "ETS/26-27/0412",
            "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd", "po_id": "PO-2026-00001", "grn_ids": ["GRN-2026-00001"],
            "budget_id": "BUD-2026-0002", "invoice_date": d_str(-21), "invoice_received_date": d_str(-20), "due_date": d_str(9),
            "items": [{"item_name": "Classroom Interactive Projector 4000L", "quantity": 4.0, "unit_price": 38983.05, "tax_pct": 18.0}],
            "taxable_amount": 155932.2, "tax_amount": 28067.8, "gross_amount": 184000.0, "advance_adjustment": 0.0, "credit_note_adjustment": 0.0, "tds_deduction": 0.0,
            "payable_amount": 184000.0, "paid_amount": 184000.0, "status": "Paid",
            "three_way_match": {"matched": True, "mismatch_count": 0, "mismatches": [], "checked_at": utc_now_iso()},
            "registered_by_id": "USR-FIN", "registered_by_name": "Rajesh Gupta", "created_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "INV-2026-00002", "invoice_id": "INV-2026-00002", "vendor_invoice_number": "SCI/26-27/089",
            "vendor_id": "VEN-00003", "vendor_name": "Scientifica Lab Supplies", "po_id": "PO-2026-00002", "grn_ids": ["GRN-2026-00002"],
            "budget_id": "BUD-2026-0001", "invoice_date": d_str(-2), "invoice_received_date": d_str(-1), "due_date": d_str(28),
            "items": [{"item_name": "Digital Compound Microscope", "quantity": 3.0, "unit_price": 10169.49, "tax_pct": 18.0}],
            "taxable_amount": 30508.47, "tax_amount": 5491.53, "gross_amount": 36000.0, "advance_adjustment": 0.0, "credit_note_adjustment": 0.0, "tds_deduction": 0.0,
            "payable_amount": 36000.0, "paid_amount": 0.0, "status": "On Hold — Match Exception",
            "three_way_match": {"matched": False, "mismatch_count": 1, "mismatches": [{"type": "QUANTITY_MISMATCH", "severity": "High", "detail": "'Digital Compound Microscope' invoiced qty 3.0 exceeds accepted GRN qty 2.0 (1 unit rejected in inspection)."}], "checked_at": utc_now_iso()},
            "registered_by_id": "USR-PRC", "registered_by_name": "Priya Verma", "created_at": utc_now_iso(), "is_demo": True,
        },
    ]
    await db["invoices"].insert_many(invoices)

    payments = [
        {
            "id": "PAY-2026-00001", "payment_number": "PAY-2026-00001", "invoice_id": "INV-2026-00001",
            "vendor_invoice_number": "ETS/26-27/0412", "po_id": "PO-2026-00001", "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd",
            "budget_id": "BUD-2026-0002", "amount": 184000.0, "payment_mode": "NEFT/RTGS", "status": "Settled",
            "proposed_by_id": "USR-PRC", "proposed_by_name": "Priya Verma", "approved_by": "Rajesh Gupta",
            "bank_reference_number": "HDFCR5202611220091", "settlement_date": d_str(-15), "created_at": utc_now_iso(), "is_demo": True,
        }
    ]
    await db["payments"].insert_many(payments)

    # 12. Fixed Assets
    assets = [
        {
            "id": "AST-IT-00001", "asset_tag": "AST-IT-00001", "asset_name": "Classroom Interactive Projector 4000L",
            "category": "IT Hardware", "po_id": "PO-2026-00001", "grn_id": "GRN-2026-00001",
            "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd", "serial_number": "EPSON-4000L-882101",
            "purchase_date": d_str(-22), "purchase_cost": 46000.0, "warranty_expiry_date": d_str(708),
            "location": "Smart Classroom 10A", "department_name": "IT & Digital Learning", "custodian_type": "Department",
            "custodian_name": "Arjun Nair", "status": "In Use", "transfer_history": [], "maintenance_history": [], "verification_history": [], "is_demo": True, "created_at": utc_now_iso(),
        },
        {
            "id": "AST-IT-00002", "asset_tag": "AST-IT-00002", "asset_name": "Classroom Interactive Projector 4000L",
            "category": "IT Hardware", "po_id": "PO-2026-00001", "grn_id": "GRN-2026-00001",
            "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd", "serial_number": "EPSON-4000L-882102",
            "purchase_date": d_str(-22), "purchase_cost": 46000.0, "warranty_expiry_date": d_str(708),
            "location": "Smart Classroom 10B", "department_name": "IT & Digital Learning", "custodian_type": "Department",
            "custodian_name": "Arjun Nair", "status": "In Use", "transfer_history": [], "maintenance_history": [], "verification_history": [], "is_demo": True, "created_at": utc_now_iso(),
        },
        {
            "id": "AST-SCI-00003", "asset_tag": "AST-SCI-00003", "asset_name": "Analytical Precision Balance 0.001g",
            "category": "Lab Equipment", "po_id": "", "grn_id": "",
            "vendor_id": "VEN-00003", "vendor_name": "Scientifica Lab Supplies", "serial_number": "SHIM-BAL-44912",
            "purchase_date": d_str(-320), "purchase_cost": 38500.0, "warranty_expiry_date": d_str(45),
            "location": "Chemistry Lab Bench 1", "department_name": "Science & Laboratories", "custodian_type": "Individual",
            "custodian_name": "Dr. Meera Iyer", "status": "In Use", "transfer_history": [], "maintenance_history": [{"maintenance_id": "MNT-001", "maintenance_type": "Calibration", "issue_description": "Annual weight calibration", "estimated_cost": 0.0, "is_chargeable": False, "performed_date": d_str(-30), "logged_by": "Deepak Joshi"}], "verification_history": [], "is_demo": True, "created_at": utc_now_iso(),
        },
    ]
    await db["fixed_assets"].insert_many(assets)

    # 13. Contracts & AMC (one expiring soon in 24 days!)
    contracts = [
        {
            "id": "CTR-2026-0001", "contract_number": "CTR-2026-0001", "title": "Campus 24x7 Security & Gate Access Contract",
            "contract_type": "Security Services", "vendor_id": "VEN-00005", "vendor_name": "SafeGuard Facility & Security Services",
            "start_date": d_str(-340), "expiry_date": d_str(24), "contract_amount": 720000.0, "billed_to_date": 660000.0,
            "renewal_frequency": "Annual", "payment_frequency": "Monthly", "notice_period_days": 30,
            "contract_owner_name": "Rohan Kulkarni", "department_name": "Facilities & Maintenance",
            "sla_terms": "12 trained guards across 3 shifts, 99% attendance SLA, visitor register digital sync",
            "auto_renew": False, "status": "Active", "service_receipts": [{"service_receipt_id": "SRV-2026-0001", "period_label": "Last Month", "service_date": d_str(-5), "sla_met": True, "sla_score_pct": 99.2, "deduction_amount": 0.0, "remarks": "Full shift coverage verified"}],
            "variations": [], "renewal_history": [], "created_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "CTR-2026-0002", "contract_number": "CTR-2026-0002", "title": "Google Workspace & LMS Classroom Licenses",
            "contract_type": "Software Subscription", "vendor_id": "VEN-00001", "vendor_name": "EduTech Solutions Pvt Ltd",
            "start_date": d_str(-150), "expiry_date": d_str(215), "contract_amount": 240000.0, "billed_to_date": 240000.0,
            "renewal_frequency": "Annual", "payment_frequency": "Annual", "notice_period_days": 45,
            "contract_owner_name": "Arjun Nair", "department_name": "IT & Digital Learning",
            "sla_terms": "99.9% uptime SLA, 250 Faculty + Lab licenses", "auto_renew": False,
            "licenses_purchased": 250, "licenses_assigned": 218, "licenses_active": 196,
            "status": "Active", "service_receipts": [], "variations": [], "renewal_history": [], "created_at": utc_now_iso(), "is_demo": True,
        },
    ]
    await db["contracts"].insert_many(contracts)

    # 14. Annual Procurement Plan
    plans = [
        {
            "id": "APP-2026-0001", "plan_code": "APP-2026-0001", "fiscal_year": "FY 2026-27",
            "department_id": "DEP-IT", "department_name": "IT & Digital Learning",
            "item_name": "Student Learning Laptop (i5/16GB/512GB)", "category": "IT Hardware",
            "item_type": "Capital Asset", "demand_type": "New", "planned_quantity": 10.0, "unit_of_measurement": "Nos",
            "estimated_unit_cost": 52000.0, "estimated_total_cost": 520000.0, "target_quarter": "Q2 (Jul-Sep)",
            "planned_procurement_month": "2026-07", "budget_id": "BUD-2026-0002", "justification": "Senior coding curriculum upgrade",
            "status": "Approved Baseline", "authorizes_purchase_automatically": False, "created_by_name": "Arjun Nair", "created_at": utc_now_iso(), "is_demo": True,
        },
        {
            "id": "APP-2026-0002", "plan_code": "APP-2026-0002", "fiscal_year": "FY 2026-27",
            "department_id": "DEP-SPT", "department_name": "Sports & Athletics",
            "item_name": "Synthetic Athletics Track & Cricket Turf Nets", "category": "Sports & Co-Curricular",
            "item_type": "Consumable", "demand_type": "Replacement", "planned_quantity": 2.0, "unit_of_measurement": "Sets",
            "estimated_unit_cost": 65000.0, "estimated_total_cost": 130000.0, "target_quarter": "Q3 (Oct-Dec)",
            "planned_procurement_month": "2026-10", "budget_id": "BUD-2026-0005", "justification": "Annual sports meet preparation",
            "status": "Submitted for Plan Review", "authorizes_purchase_automatically": False, "created_by_name": "Dr. Meera Iyer", "created_at": utc_now_iso(), "is_demo": True,
        },
    ]
    await db["annual_plans"].insert_many(plans)

    # 15. Initial Seeded Notifications & Audit Logs & Counters
    notifications = [
        {"id": "NTF-DEMO-01", "created_at": utc_now_iso(), "title": "Stock Check Pending: REQ-2026-00001 & REQ-2026-00002", "message": "2 HOD-approved Science requirements await Store stock verification before any external procurement.", "category": "Inventory", "severity": "warning", "target_roles": ["Store Manager"], "entity_type": "Requirement", "entity_id": "REQ-2026-00002", "action_url": "/requirements", "read_by": [], "is_demo": True},
        {"id": "NTF-DEMO-02", "created_at": utc_now_iso(), "title": "3-Way Match Exception on INV-2026-00002", "message": "Scientifica invoice billed 3 units while GRN accepted 2 units. Placed on Hold.", "category": "Finance", "severity": "urgent", "target_roles": ["Finance Officer", "Procurement Officer"], "entity_type": "Invoice", "entity_id": "INV-2026-00002", "action_url": "/invoices", "read_by": [], "is_demo": True},
        {"id": "NTF-DEMO-03", "created_at": utc_now_iso(), "title": "Contract Expiring Soon: CTR-2026-0001", "message": "Campus 24x7 Security Contract expires in 24 days. Initiate renewal or re-sourcing.", "category": "Contracts", "severity": "warning", "target_roles": ["Contract Manager", "Principal", "Management/Admin"], "entity_type": "Contract", "entity_id": "CTR-2026-0001", "action_url": "/contracts", "read_by": [], "is_demo": True},
        {"id": "NTF-DEMO-04", "created_at": utc_now_iso(), "title": "Low Stock Alert: A4 Copier Paper & Glass Beakers", "message": "A4 Copier Paper (12 avail <= 25 reorder) and 250ml Beakers (8 avail <= 15 reorder).", "category": "Inventory", "severity": "warning", "target_roles": ["Store Manager", "Procurement Officer"], "entity_type": "InventoryItem", "entity_id": "ITM-00004", "action_url": "/inventory", "read_by": [], "is_demo": True},
    ]
    await db["notifications"].insert_many(notifications)

    await db["audit_logs"].insert_one({
        "id": "AUD-DEMO-SEED", "timestamp": utc_now_iso(), "user_id": "SYSTEM", "user_name": "EduProcure Seeder",
        "user_role": "System", "action": "DEMO_DATA_INITIALIZED", "module": "System", "entity_type": "Database", "entity_id": "SEED",
        "reason": "Initialized Prakriti School demonstration dataset (marked is_demo=true)",
    })

    # Initialize sequence counters beyond seeded records
    counters = [
        {"key": f"REQ-{now.year}", "seq": 4},
        {"key": f"PR-{now.year}", "seq": 2},
        {"key": f"RFQ-{now.year}", "seq": 1},
        {"key": f"QUO-{now.year}", "seq": 3},
        {"key": f"PO-{now.year}", "seq": 3},
        {"key": f"GRN-{now.year}", "seq": 2},
        {"key": f"INV-{now.year}", "seq": 2},
        {"key": f"PAY-{now.year}", "seq": 1},
        {"key": "VEN", "seq": 6},
        {"key": "ITM", "seq": 6},
        {"key": "AST", "seq": 3},
        {"key": f"CTR-{now.year}", "seq": 2},
        {"key": f"SRV-{now.year}", "seq": 1},
        {"key": f"APP-{now.year}", "seq": 2},
        {"key": f"BUD-{now.year}", "seq": 5},
    ]
    await db["counters"].insert_many(counters)
