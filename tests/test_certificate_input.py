"""I dati amministrativi veri al posto di quelli d'esempio del modello di certificato."""

from __future__ import annotations

import json
import sys
from datetime import date

from calibration_engine.certificate_input import UNKNOWN, certificate_input, customer_block
from calibration_engine.jobs import CERT_TEMPLATE
from calibration_engine.pipeline import pipeline_dir

SCRIPTS = str(pipeline_dir() / "scripts")
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

ACME = {
    "source": "COMPANY",
    "companyId": 3,
    "name": "Acme",
    "legalName": "Acme Surgelati S.p.A.",
    "vatNumber": "12345678903",
    "address": "Via Roma 1",
    "postalCode": "10121",
    "city": "Torino",
    "province": "TO",
    "country": "IT",
    "pec": "acme@pec.example.it",
    "sdiCode": "ABC1234",
}

CONTEXT = {
    "session": {"id": 42, "operatorName": "Anna Bianchi", "startedAt": "2026-11-20T09:00:00+01:00", "endedAt": "2026-11-21T17:30:00+01:00"},
    "laboratory": {"name": "Laboratorio di prova", "address": "Via del Laboratorio 2", "postalCode": "10129", "city": "Torino", "country": "IT", "accreditation": None},
}


def _template() -> dict:
    return json.loads(CERT_TEMPLATE.read_text(encoding="utf-8"))


def test_il_cliente_il_laboratorio_e_le_date_della_taratura():
    template = _template()
    out = certificate_input(template, CONTEXT, {"customer": ACME}, today=date(2026, 11, 22))
    calibration = out["template_parts"]["calibration_specific_data"]
    company = out["template_parts"]["company_data"]
    organization = out["template_parts"]["organization_data"]

    assert calibration["customer"]["name"] == "Acme Surgelati S.p.A.", "la ragione sociale, non il nome breve"
    assert calibration["customer"]["city"] == "Torino" and calibration["customer"]["post_code"] == "10121"
    assert calibration["customer"]["address_lines"] == ["Via Roma 1"]
    assert calibration["customer"]["email"] == "", "la PEC resta nell'anagrafica"
    assert calibration["issue_date"] == "2026-11-22"
    assert calibration["measurement_dates"] == "2026-11-20..2026-11-21"
    assert calibration["receipt_date"] == "2026-11-20"
    assert calibration["request_number"] == UNKNOWN and calibration["receiver"] == UNKNOWN
    assert company["org_name"] == "Laboratorio di prova"
    assert company["address_lines"] == ["Via del Laboratorio 2", "10129 Torino, IT"]
    assert company["accreditation_line"] == "", "senza accreditamento in anagrafica non se ne dichiara uno"
    assert "fake" not in json.dumps(out) and "ThermoTech" not in json.dumps(out)
    assert organization["executed_by"] == "Anna Bianchi"
    assert organization["authorised_by"] == "", "chi approva si sa solo dopo"

    assert template == _template(), "il modello non si tocca"


def test_il_numero_e_quello_riservato_per_il_certificato():
    template = _template()
    example = template["template_parts"]["calibration_specific_data"]["certificate_number"]
    out = certificate_input(template, CONTEXT, {"customer": ACME}, today=date(2026, 11, 22), number="LAB-2026-0007")
    calibration = out["template_parts"]["calibration_specific_data"]
    assert calibration["certificate_number"] == "LAB-2026-0007", "diventa l'uniqueIdentifier del DCC e il numero del PDF"
    assert calibration["certificate_id"] == "LAB-2026-0007"
    assert example not in json.dumps(out), "nessuna traccia del numero d'esempio del modello"


def test_senza_cliente_ne_laboratorio_non_si_inventa_niente():
    out = certificate_input(_template(), {"session": {"id": 1}}, {}, today=date(2026, 11, 22))
    calibration = out["template_parts"]["calibration_specific_data"]
    assert calibration["certificate_number"] == UNKNOWN, "senza numero riservato, non quello del modello"
    assert calibration["customer"] == UNKNOWN
    assert calibration["location"] == UNKNOWN
    assert out["template_parts"]["organization_data"]["executed_by"] == UNKNOWN
    assert customer_block(None) == UNKNOWN
    company = out["template_parts"]["company_data"]
    assert company["org_name"] == UNKNOWN and company["address_lines"] == [], "nome e sede del modello no"
    assert calibration["environment"]["temperature"] == UNKNOWN, "niente (23,0 ± 1,5) °C d'esempio"
    assert out["template_parts"]["sensor_method_template"]["traceability_chain_ids"] == []


SENSOR = {"modelName": "TemperatureSensorNTC", "mpn": "NTCLP450E3", "manufacturer": "Vishay", "type": "thermometer", "unit": "\\degreeCelsius"}

PROCEDURE = {
    "name": "Taratura per confronto in pozzetto a secco",
    "dsi": "\\degreeCelsius",
    "points": [-20.0, 0.0, 20.0, 40.0],
    "stability": {"slopeMax": 0.01, "dsi": "\\kelvin\\per\\minute", "window": "PT5M"},
    "readings": {"blockSize": 20, "blocks": 10},
    "hysteresis": False,
    "asLeft": {"points": [-10.0, 30.0]},
    "methodUncertainty": [{"name": "uniformita' assiale del pozzetto", "u": 0.02, "dsi": "\\kelvin"}],
}

SESSION_CONTEXT = {
    **CONTEXT,
    "session": {**CONTEXT["session"], "procedure": {"templateId": 401, "version": "1.0.0"}, "ambient": {"temperature": 22.4, "humidity": 41}},
    "reference": {"name": "Fluke 9142", "serialNumber": "B12345", "manufacturer": "Fluke", "model": "9142"},
    "referenceCertificate": {
        "number": "LAT-999-123",
        "revision": 2,
        "issuer": "Laboratorio accreditato",
        "issuerAccreditation": "ACCREDIA LAT N° 999",
        "validUntil": "2027-12-31T00:00:00Z",
        "points": [{"expandedU": 0.02, "k": 2.0}, {"expandedU": 0.04, "k": 2.0}],
    },
    "steps": [{"phase": "AS_FOUND", "sensorIndex": 0, "setpoint": s} for s in (40.0, -20.0, 0.0, 20.0, 0.0)],
}

ITEM = {"customer": ACME, "muExtendedId": 0x1A2B3C4D, "sensorIndex": 0, "modelName": "TemperatureSensorNTC"}


def test_oggetto_metodo_condizioni_e_riferibilita_vengono_dalla_sessione():
    """ISO/IEC 17025 § 7.8.2.1 f e § 7.8.4.1 b-c: niente forno Fluke 1502A, INRIM o LAT-042."""
    out = certificate_input(_template(), SESSION_CONTEXT, ITEM, today=date(2026, 11, 30), number="LAB-2026-0009", sensor=SENSOR, procedure=PROCEDURE)
    parts = out["template_parts"]
    method = parts["sensor_method_template"]
    calibration = parts["calibration_specific_data"]

    assert method["item"] == "Thermometer TemperatureSensorNTC"
    assert (method["manufacturer"], method["model"]) == ("Vishay", "NTCLP450E3")
    assert method["serial_number"] == "MU 0x1A2B3C4D, sensor 0"
    assert method["procedure_code"] == "401 v1.0.0"
    assert "401 v1.0.0" in method["calibration_method"] and "Fluke 9142 s/n B12345" in method["calibration_method"]
    assert calibration["conditions"][:2] == ["Calibration range: -20 °C to 40 °C", "Calibration points: -20, 0, 20, 40 °C"], "i gradini misurati, in ordine"
    assert "Stability criterion: reference drift ≤ 0.01 K/min over 5 min" in calibration["conditions"]
    assert "Points measured in one direction" in calibration["conditions"]
    assert calibration["environment"]["temperature"].startswith("22.4 °C") and calibration["environment"]["temperature_value"] == 22.4
    assert calibration["environment"]["relative_humidity"].startswith("41 %")
    statement = parts["organization_data"]["traceability_statement"]
    assert "LAT-999-123 rev. 2" in statement and "ACCREDIA LAT N° 999" in statement and "2027-12-31" in statement
    assert method["traceability_certificate_ids"] == ["LAT-999-123 rev. 2"]
    assert "U ≤ 0.04 °C (k = 2)" in method["starting_uncertainties"]
    assert parts["pdf_template_data"]["footer_left_text"].endswith("LAB-2026-0009")
    assert parts["pdf_template_data"]["measurement_note_template"] == ""
    dump = json.dumps(out, ensure_ascii=False)
    for example in ("DIGITAL thermometer", "PRO-CAL-MST-003", "1502A", "INRIM", "LAT-042", "0.1 mA", "+39 02", "calibration@", "23.0 +/- 1.5", "measurestream 001", "MS-CAL-2026"):
        assert example not in dump, f"dato d'esempio del modello: {example}"


def test_un_numero_di_accreditamento_va_anche_da_solo_per_il_dcc():
    context = {**CONTEXT, "laboratory": {**CONTEXT["laboratory"], "accreditation": "ACCREDIA LAT N° 123", "accreditationNumber": "LAT N° 123"}}
    out = certificate_input(_template(), context, {"customer": ACME}, today=date(2026, 11, 30))
    assert out["template_parts"]["organization_data"]["accreditation_code"] == "LAT N° 123", "diventa calibrationLaboratoryCode"


def test_un_accreditamento_in_anagrafica_va_nel_certificato():
    context = {**CONTEXT, "laboratory": {**CONTEXT["laboratory"], "accreditation": "ACCREDIA LAT n. 123"}}
    out = certificate_input(_template(), context, {"customer": ACME}, today=date(2026, 11, 22))
    assert out["template_parts"]["company_data"]["accreditation_line"].endswith("ACCREDIA LAT n. 123")
    assert "ACCREDIA LAT n. 123" in out["template_parts"]["organization_data"]["accreditation_body"]


def test_il_pdf_scrive_il_cliente_in_una_riga_e_il_dcc_lo_legge_a_campi():
    from certificato_funzione import customer_name, customer_text
    from generate_dcc_xml import _customer_dict

    block = customer_block(ACME)
    assert customer_text(block) == "Acme Surgelati S.p.A. | Via Roma 1, 10121 Torino (TO), IT | VAT IT12345678903"
    assert customer_name(block) == "Acme Surgelati S.p.A."
    assert customer_text("ThermoTech | Via Industriale 88") == "ThermoTech | Via Industriale 88", "la stringa del modello passa com'e'"

    dcc = _customer_dict(block)
    assert (dcc["name"], dcc["city"], dcc["postCode"], dcc["country"]) == ("Acme Surgelati S.p.A.", "Torino", "10121", "IT")
