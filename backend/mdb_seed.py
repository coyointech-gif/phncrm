"""Rescigo working structure seed data (not an official government classification)."""

STAKEHOLDER_CATEGORIES = {
    "medical_professional": "Medical professionals",
    "healthcare_establishment": "Healthcare establishments",
    "diagnostic_service": "Diagnostic services",
    "medicine_business": "Medicine businesses",
    "equipment_business": "Equipment businesses",
    "home_healthcare": "Home healthcare",
    "other_service": "Other service partners",
}

SUBCATEGORY_TO_STAKEHOLDER = {
    "doctor": "medical_professional", "lab": "diagnostic_service", "home_diagnosis": "diagnostic_service",
    "pharmacy": "medicine_business", "medicine_delivery": "medicine_business",
    "equipment_sale": "equipment_business", "equipment_rental": "equipment_business", "rental_delivery": "equipment_business",
    "home_nursing": "home_healthcare",
}

# Department code -> (name, system, [(speciality code, name, [subspecialities])])
DEPARTMENTS = [
    ("GENMED", "General Medicine", "modern_medicine", [("INTMED", "Internal Medicine", ["Geriatric Medicine", "Infectious Diseases"]), ("FAMMED", "Family Medicine", [])]),
    ("GENSUR", "General Surgery", "modern_medicine", [("GSURG", "General Surgery", ["Laparoscopic Surgery", "Bariatric Surgery"]), ("PLAST", "Plastic & Reconstructive Surgery", ["Burns Care"])]),
    ("PAED", "Paediatrics", "modern_medicine", [("PAEDS", "Paediatrics", ["Neonatology", "Paediatric Cardiology"]), ("PAEDSUR", "Paediatric Surgery", [])]),
    ("OBG", "Obstetrics & Gynaecology", "modern_medicine", [("OBGYN", "Obstetrics & Gynaecology", ["Reproductive Medicine", "Gynaecologic Oncology", "Fetal Medicine"])]),
    ("ORTHO", "Orthopaedics", "modern_medicine", [("ORTHOS", "Orthopaedics", ["Joint Replacement", "Spine Surgery", "Sports Medicine"])]),
    ("CARDIO", "Cardiology & Cardiac Sciences", "modern_medicine", [("CARD", "Cardiology", ["Interventional Cardiology", "Electrophysiology"]), ("CTVS", "Cardiothoracic & Vascular Surgery", [])]),
    ("NEURO", "Neurosciences", "modern_medicine", [("NEUR", "Neurology", ["Stroke Medicine", "Epileptology"]), ("NSURG", "Neurosurgery", [])]),
    ("RENAL", "Nephrology & Urology", "modern_medicine", [("NEPH", "Nephrology", ["Dialysis & Transplant Medicine"]), ("URO", "Urology", ["Andrology"])]),
    ("GASTRO", "Gastroenterology & Hepatology", "modern_medicine", [("GAST", "Medical Gastroenterology", ["Hepatology"]), ("SGAST", "Surgical Gastroenterology", [])]),
    ("PULMO", "Pulmonology & Respiratory Medicine", "modern_medicine", [("PULM", "Pulmonology", ["Sleep Medicine", "Interventional Pulmonology"])]),
    ("ONCO", "Oncology", "modern_medicine", [("MONC", "Medical Oncology", ["Haemato-Oncology"]), ("SONC", "Surgical Oncology", []), ("RONC", "Radiation Oncology", [])]),
    ("ENT", "ENT (Otorhinolaryngology)", "modern_medicine", [("ENTS", "ENT", ["Head & Neck Surgery", "Audiology"])]),
    ("OPHTH", "Ophthalmology", "modern_medicine", [("OPHS", "Ophthalmology", ["Retina", "Cornea", "Glaucoma"])]),
    ("DERM", "Dermatology", "modern_medicine", [("DERMS", "Dermatology, Venereology & Leprosy", ["Cosmetology", "Trichology"])]),
    ("PSYCH", "Psychiatry & Behavioural Health", "modern_medicine", [("PSY", "Psychiatry", ["Child & Adolescent Psychiatry", "De-addiction"]), ("CPSY", "Clinical Psychology", [])]),
    ("ENDO", "Endocrinology & Metabolism", "modern_medicine", [("ENDOS", "Endocrinology", ["Diabetology", "Thyroid Disorders"])]),
    ("ANAES", "Anaesthesia, Critical Care & Pain", "modern_medicine", [("ANAE", "Anaesthesiology", ["Pain Medicine"]), ("CCM", "Critical Care Medicine", [])]),
    ("EMER", "Emergency Medicine", "modern_medicine", [("EMED", "Emergency Medicine", ["Trauma Care"])]),
    ("DIAG", "Radiology & Laboratory Medicine", "modern_medicine", [("RAD", "Radiodiagnosis", ["Interventional Radiology"]), ("PATH", "Pathology", ["Histopathology"]), ("MICRO", "Microbiology", []), ("BIOC", "Biochemistry", [])]),
    ("DENT", "Dentistry & Oral Health", "dental", [("DENTS", "General Dentistry", []), ("ORTHD", "Orthodontics", []), ("ENDOD", "Conservative Dentistry & Endodontics", []), ("OMFS", "Oral & Maxillofacial Surgery", [])]),
    ("AYUR", "Ayurveda", "ayurveda", [("KAYA", "Kayachikitsa", []), ("PANCHA", "Panchakarma", []), ("SHALYA", "Shalya Tantra", []), ("KAUMARA", "Kaumarabhritya", [])]),
    ("HOMOEO", "Homoeopathy", "homoeopathy", [("HMM", "Homoeopathic Materia Medica", []), ("HPRAC", "Practice of Medicine (Homoeopathy)", [])]),
    ("SIDDHA", "Siddha", "siddha", [("SMARUTH", "Maruthuvam", []), ("SVARMAM", "Varmam", [])]),
    ("UNANI", "Unani", "unani", [("UMOALIJAT", "Moalijat", []), ("UIBT", "Ilaj-bit-Tadbeer", [])]),
    ("NATYOGA", "Naturopathy & Yoga", "naturopathy_yoga", [("NATURO", "Naturopathy", []), ("YOGA", "Yoga Therapy", [])]),
]

SERVICES = [("SVC-OPCONS", "OP Consultation", "GENMED"), ("SVC-TELE", "Teleconsultation", "GENMED"), ("SVC-ECG", "ECG", "CARDIO"),
            ("SVC-ECHO", "Echocardiography", "CARDIO"), ("SVC-DIAL", "Haemodialysis", "RENAL"), ("SVC-ENDO", "Upper GI Endoscopy", "GASTRO"),
            ("SVC-XRAY", "X-Ray", "DIAG"), ("SVC-USG", "Ultrasound", "DIAG"), ("SVC-PANCHA", "Panchakarma Therapy", "AYUR"), ("SVC-PHYSIO", "Physiotherapy Session", "ORTHO")]

# code, full name, level, system, authority, professions
QUALIFICATIONS = [
    ("MBBS", "Bachelor of Medicine and Bachelor of Surgery", "ug", "modern_medicine", "NMC", "doctor"),
    ("BDS", "Bachelor of Dental Surgery", "ug", "dental", "DCI", "dentist"),
    ("BAMS", "Bachelor of Ayurvedic Medicine and Surgery", "ug", "ayurveda", "NCISM", "ayush_doctor"),
    ("BHMS", "Bachelor of Homoeopathic Medicine and Surgery", "ug", "homoeopathy", "NCH", "ayush_doctor"),
    ("BSMS", "Bachelor of Siddha Medicine and Surgery", "ug", "siddha", "NCISM", "ayush_doctor"),
    ("BUMS", "Bachelor of Unani Medicine and Surgery", "ug", "unani", "NCISM", "ayush_doctor"),
    ("BNYS", "Bachelor of Naturopathy and Yogic Sciences", "ug", "naturopathy_yoga", "State Council", "ayush_doctor"),
    ("MD", "Doctor of Medicine", "pg", "modern_medicine", "NMC", "doctor"),
    ("MS", "Master of Surgery", "pg", "modern_medicine", "NMC", "doctor"),
    ("DNB", "Diplomate of National Board", "pg", "modern_medicine", "NBEMS", "doctor"),
    ("DM", "Doctorate of Medicine", "super_speciality", "modern_medicine", "NMC", "doctor"),
    ("MCH", "Magister Chirurgiae", "super_speciality", "modern_medicine", "NMC", "doctor"),
    ("DRNB", "Doctorate of National Board", "super_speciality", "modern_medicine", "NBEMS", "doctor"),
    ("MDS", "Master of Dental Surgery", "pg", "dental", "DCI", "dentist"),
    ("MD-AYU", "MD (Ayurveda)", "pg", "ayurveda", "NCISM", "ayush_doctor"),
    ("MD-HOM", "MD (Homoeopathy)", "pg", "homoeopathy", "NCH", "ayush_doctor"),
    ("ANM", "Auxiliary Nurse Midwife", "nursing", "nursing", "INC / State Nursing Council", "nurse"),
    ("GNM", "General Nursing and Midwifery", "nursing", "nursing", "INC / State Nursing Council", "nurse"),
    ("BSCN", "B.Sc Nursing", "nursing", "nursing", "INC / State Nursing Council", "nurse"),
    ("MSCN", "M.Sc Nursing", "nursing", "nursing", "INC / State Nursing Council", "nurse"),
    ("DPHARM", "Diploma in Pharmacy", "pharmacy", "pharmacy", "PCI / State Pharmacy Council", "pharmacist"),
    ("BPHARM", "Bachelor of Pharmacy", "pharmacy", "pharmacy", "PCI / State Pharmacy Council", "pharmacist"),
    ("MPHARM", "Master of Pharmacy", "pharmacy", "pharmacy", "PCI", "pharmacist"),
    ("PHARMD", "Doctor of Pharmacy", "pharmacy", "pharmacy", "PCI", "pharmacist"),
    ("BPT", "Bachelor of Physiotherapy", "allied", "allied", "State Allied Health Council", "physiotherapist"),
    ("MPT", "Master of Physiotherapy", "allied", "allied", "State Allied Health Council", "physiotherapist"),
    ("MA-PSY", "MA / M.Sc Psychology", "allied", "allied", "University", "psychologist"),
    ("MPHIL-CP", "M.Phil Clinical Psychology", "allied", "allied", "RCI", "psychologist"),
    ("BMLT", "B.Sc Medical Laboratory Technology", "allied", "allied", "State Allied Health Council", "lab_technician"),
    ("DMLT", "Diploma in Medical Laboratory Technology", "diploma", "allied", "State Board", "lab_technician"),
    ("FELLOW", "Fellowship (speciality-specific)", "fellowship", "modern_medicine", "Issuing institution", "doctor"),
    ("DIPLOMA-MED", "Postgraduate Diploma (medical)", "diploma", "modern_medicine", "NMC / NBEMS", "doctor"),
]

# code, name, profession, authority, validity years, renewal rule, independent practice
LICENCES = [
    ("LIC-SMC", "State Medical Council / NMC registration", "doctor", "NMC / Travancore-Cochin Medical Council", 5, "Renew per council rules", True),
    ("LIC-DENT", "State Dental Council registration", "dentist", "Kerala State Dental Council", 5, "Renew per council rules", True),
    ("LIC-AYUSH", "AYUSH (Ayurveda/Siddha/Unani) practitioner registration", "ayush_doctor", "Travancore-Cochin Council for Modern & Indian Systems", 5, "Renew per council rules", True),
    ("LIC-HOM", "Homoeopathy practitioner registration", "ayush_doctor", "Kerala State Homoeopathy Council", 5, "Renew per council rules", True),
    ("LIC-KNMC", "Kerala Nurses and Midwives Council registration", "nurse", "Kerala Nurses and Midwives Council", 5, "Renewal every 5 years", False),
    ("LIC-KSPC", "Kerala State Pharmacy Council registration", "pharmacist", "Kerala State Pharmacy Council", 5, "Annual/periodic renewal per council", False),
    ("LIC-PHYSIO", "Physiotherapy registration", "physiotherapist", "Kerala State Allied & Healthcare Council", 5, "Renew per council rules", False),
    ("LIC-ALLIED", "Allied health professional registration", "allied", "Kerala State Allied & Healthcare Council", 5, "Renew per council rules", False),
    ("LIC-DRUG", "Drug licence (retail / wholesale, Form 20/21)", "pharmacy", "State Drugs Control Department", 5, "Retain; renew per Drugs & Cosmetics Rules", False),
    ("LIC-CEA", "Clinical Establishment registration", "establishment", "Kerala Clinical Establishments Council", 5, "Renew before expiry", False),
]

THERAPEUTIC = ["Analgesics & Antipyretics", "Antibiotics & Anti-infectives", "Antidiabetics", "Cardiovascular", "Antihypertensives", "Gastrointestinal & Antacids",
               "Respiratory & Anti-asthmatics", "Antihistamines & Anti-allergics", "Vitamins, Minerals & Supplements", "Hormones & Thyroid", "Central Nervous System",
               "Psychiatric medicines", "Dermatologicals", "Ophthalmic & Otic", "Oncology", "Vaccines & Immunologicals", "Antivirals & Antifungals", "Anticoagulants & Antiplatelets",
               "Musculoskeletal & NSAIDs", "Ayurvedic & Herbal products"]

# brand, generic, manufacturer, form, strength, therapeutic category, schedule (provisional)
EXAMPLE_MEDICINES = [
    ("Dolo 650", "Paracetamol", "Micro Labs", "tablet", "650 mg", "Analgesics & Antipyretics", "OTC"),
    ("Glycomet 500", "Metformin", "USV", "tablet", "500 mg", "Antidiabetics", "H"),
    ("Augmentin 625 Duo", "Amoxicillin + Clavulanic acid", "GSK", "tablet", "500 mg + 125 mg", "Antibiotics & Anti-infectives", "H"),
    ("Pan 40", "Pantoprazole", "Alkem", "tablet", "40 mg", "Gastrointestinal & Antacids", "H"),
    ("Telma 40", "Telmisartan", "Glenmark", "tablet", "40 mg", "Antihypertensives", "H"),
    ("Azithral 500", "Azithromycin", "Alembic", "tablet", "500 mg", "Antibiotics & Anti-infectives", "H"),
    ("Thyronorm 50", "Levothyroxine", "Abbott", "tablet", "50 mcg", "Hormones & Thyroid", "H"),
    ("Ecosprin 75", "Aspirin", "USV", "tablet", "75 mg", "Anticoagulants & Antiplatelets", "OTC"),
]

EQUIPMENT_CATEGORIES = {
    "Mobility aids": ["Wheelchair", "Walker", "Crutches", "Walking stick", "Patient lift"],
    "Respiratory care": ["Oxygen concentrator", "Oxygen cylinder", "CPAP / BiPAP", "Nebulizer", "Suction machine"],
    "Patient monitoring": ["Multipara monitor", "Pulse oximeter", "BP monitor", "Glucometer", "ECG machine"],
    "Hospital beds & furniture": ["Manual hospital bed", "Motorised ICU bed", "Air mattress", "Over-bed table", "Commode chair"],
    "Home care & daily living": ["Bathing chair", "Bedpan & urinal", "Hot & cold packs", "Feeding pump"],
    "Diagnostic devices": ["Thermometer", "Stethoscope", "Weighing scale", "Portable ultrasound"],
    "Therapy & rehabilitation": ["TENS unit", "Traction kit", "CPM machine", "Exercise equipment"],
    "Surgical & clinical instruments": ["Dressing set", "Autoclave", "Surgical instrument set", "Examination lamp"],
}

# code, name, stakeholder categories, required, has_expiry, sensitive
DOC_TYPES = [
    ("DOC-PAN", "PAN card", list(STAKEHOLDER_CATEGORIES), True, False, True),
    ("DOC-BANK", "Bank proof (cancelled cheque / passbook)", list(STAKEHOLDER_CATEGORIES), True, False, True),
    ("DOC-GST", "GST registration certificate (if GST applies)", list(STAKEHOLDER_CATEGORIES), False, False, False),
    ("DOC-DEGREE", "Degree / qualification certificate", ["medical_professional", "home_healthcare"], True, False, False),
    ("DOC-COUNCIL", "Council registration certificate", ["medical_professional", "home_healthcare"], True, True, True),
    ("DOC-CEA", "Clinical Establishment registration", ["healthcare_establishment", "diagnostic_service"], True, True, True),
    ("DOC-DRUGLIC", "Drug licence (Form 20/21)", ["medicine_business"], True, True, True),
    ("DOC-PHARMACIST", "Registered pharmacist certificate", ["medicine_business"], True, True, False),
    ("DOC-NABL", "NABL accreditation (optional)", ["diagnostic_service"], False, True, False),
    ("DOC-PCB", "Pollution Control Board consent", ["healthcare_establishment", "diagnostic_service"], False, True, False),
    ("DOC-MDLIC", "Medical device licence / dealer registration", ["equipment_business"], False, True, False),
    ("DOC-TRADE", "Trade / municipal licence", ["healthcare_establishment", "medicine_business", "equipment_business", "other_service"], False, True, False),
]
