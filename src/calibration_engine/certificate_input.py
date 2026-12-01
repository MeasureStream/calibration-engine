"""I dati del certificato: quelli veri al posto degli esempi del modello.

La pipeline di Mario scrive nel DCC e nel PDF cliente, laboratorio, persone, date, oggetto
tarato, metodo, condizioni e riferibilita' prendendoli da
``template_in/certificato_funzione_input.json``, che porta dati di esempio: un cliente di
Brescia, un accreditamento «fake», un «DIGITAL thermometer», un forno con un Fluke 1502A,
condizioni ambientali di (23,0 ± 1,5) °C, una catena di riferibilita' con certificati
«LAT-042-…» inventati. Qui se ne fa una copia con cio' che metrology-service sa davvero, e la si
passa alla pipeline con ``--cert-input``:

- il cliente dall'anagrafica (lo stesso che il certificato copiera' quando nasce in bozza);
- il laboratorio interno, se l'anagrafica ne ha la sede e l'accreditamento;
- il tecnico della sessione e le date della sessione;
- l'oggetto tarato: il modello del sensore dal suo template, la MU e l'indice;
- il metodo: la procedura che la sessione cita, con i suoi punti e i suoi criteri;
- le condizioni ambientali che il Raspberry dichiara all'apertura della sessione (``ambient``);
- la riferibilita': il campione della sessione e il suo certificato in vigore.

ISO/IEC 17025 § 7.8.2.1 f e § 7.8.4.1 b-c vogliono metodo, condizioni e riferibilita' nel
certificato (ecosistema § 2.2.1): un esempio li avrebbe dichiarati falsi. Cio' che il sistema non
sa non si inventa: si scrive «—». Il numero del certificato lo riserva metrology-service quando
chiede i documenti e arriva nei parametri del job DOCUMENTS (``certificateNumbers``, per id
dell'esemplare): e' lo stesso della bozza che nascera', e diventa l'``uniqueIdentifier`` del DCC
(ROADMAP_TECNICA § 15).
"""

from __future__ import annotations

import copy
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

UNKNOWN = "—"

#: Le unita' D-SI che il certificato scrive come simbolo; le altre perdono solo le barre.
_UNITS = {
    "\\degreeCelsius": "°C",
    "\\kelvin": "K",
    "\\percent": "%",
    "\\pascal": "Pa",
    "\\hecto\\pascal": "hPa",
    "\\kilo\\pascal": "kPa",
    "\\kelvin\\per\\minute": "K/min",
    "\\one": "",
}


def load_template(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def customer_block(customer: dict[str, Any] | None) -> dict[str, Any] | str:
    """Il cliente nella forma che la pipeline accetta: il dizionario di ``_customer_dict``.

    Senza cliente (il proprietario dell'esemplare non sta in nessuna azienda) resta «—».
    """
    if not customer:
        return UNKNOWN
    return {
        "name": customer.get("legalName") or customer.get("name") or UNKNOWN,
        "address_lines": [line for line in (customer.get("address"),) if line],
        "city": customer.get("city") or "",
        "post_code": customer.get("postalCode") or "",
        "country": customer.get("country") or "IT",
        # La PEC non e' un contatto per il certificato: resta nell'anagrafica.
        "email": "",
        "phone": "",
        # Solo per il testo del PDF (certificato_funzione.customer_text); il DCC non li ha.
        "province": customer.get("province") or "",
        "vat_number": customer.get("vatNumber") or "",
    }


def _day(value: Any) -> str | None:
    text = str(value or "")
    return text[:10] if len(text) >= 10 and text[4] == "-" and text[7] == "-" else None


def _unit(dsi: Any) -> str:
    text = str(dsi or "")
    return _UNITS.get(text, text.replace("\\", " ").strip())


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None  # NaN non e' un numero da scrivere


def _fmt(value: Any) -> str:
    number = _number(value)
    return UNKNOWN if number is None else f"{number:g}"


def _duration(iso: Any) -> str:
    """``PT5M`` → «5 min»: le durate delle procedure, come si leggono."""
    match = re.fullmatch(r"PT(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?", str(iso or ""))
    if not match or not any(match.groups()):
        return str(iso or UNKNOWN)
    parts = [f"{value:g} {unit}" for value, unit in zip((_number(g) for g in match.groups()), ("h", "min", "s")) if value]
    return " ".join(parts)


def ambient_conditions(ambient: Any) -> dict[str, Any]:
    """Le condizioni ambientali della sessione, come le manda il Raspberry.

    ``{"temperature": 22.4, "humidity": 41}`` all'apertura della sessione: un valore solo, non
    un intervallo, e il certificato dice quando e' stato letto. Senza, «—»: niente tolleranze
    d'esempio. I valori numerici restano accanto al testo per il DCC (``*_value``).
    """
    values = ambient if isinstance(ambient, dict) else {}

    def first(*keys: str) -> float | None:
        return next((v for v in (_number(values.get(k)) for k in keys) if v is not None), None)

    temperature = first("temperature", "temperatureC", "ambientTemperature")
    humidity = first("humidity", "relativeHumidity", "relative_humidity", "rh")
    when = " (at the start of the calibration session)"
    return {
        "temperature": f"{temperature:.1f} °C{when}" if temperature is not None else UNKNOWN,
        "relative_humidity": f"{humidity:.0f} %{when}" if humidity is not None else UNKNOWN,
        "temperature_value": temperature,
        "relative_humidity_value": humidity,
        "recorded_at": "start of the calibration session",
    }


def _reference_text(reference: dict[str, Any] | None) -> str:
    if not reference:
        return UNKNOWN
    text = reference.get("name") or "reference standard"
    if reference.get("serialNumber"):
        text += f" s/n {reference['serialNumber']}"
    maker = " ".join(p for p in (reference.get("manufacturer"), reference.get("model")) if p)
    return f"{text} ({maker})" if maker else text


def traceability(reference: dict[str, Any] | None, certificate: dict[str, Any] | None) -> dict[str, Any]:
    """La dichiarazione di riferibilita' (ISO/IEC 17025 § 7.8.4.1 c) dal campione della sessione."""
    standard = _reference_text(reference)
    if not reference:
        return {"statement": UNKNOWN, "chain": [], "certificates": [], "labs": []}
    if not certificate:
        return {
            "statement": f"Reference standard {standard}: no calibration certificate on record.",
            "chain": [standard],
            "certificates": [],
            "labs": [],
        }
    number = f"{certificate.get('number') or UNKNOWN} rev. {certificate.get('revision') or 1}"
    lab = certificate.get("issuer") or UNKNOWN
    if certificate.get("issuerAccreditation"):
        lab += f" ({certificate['issuerAccreditation']})"
    valid = _day(certificate.get("validUntil"))
    statement = (
        f"The results are metrologically traceable to the International System of Units (SI) through the reference "
        f"standard {standard}, calibrated by {lab} with certificate {number}"
        + (f", valid until {valid}" if valid else "")
        + "."
    )
    return {"statement": statement, "chain": [standard], "certificates": [number], "labs": [lab]}


def _reference_uncertainty(certificate: dict[str, Any] | None, unit: str) -> str:
    """La U piu' grande fra i punti del certificato del campione, con il suo k."""
    points = (certificate or {}).get("points") or []
    pairs = [(_number(p.get("expandedU")), _number(p.get("k")) or 2.0) for p in points if _number(p.get("expandedU")) is not None]
    if not pairs:
        return UNKNOWN
    u, k = max(pairs)
    return f"U ≤ {u:g} {unit} (k = {k:g})".replace("  ", " ")


def _setpoints(context: dict[str, Any], item: dict[str, Any]) -> list[float]:
    """I gradini misurati davvero per questo sensore (fase AS_FOUND), in ordine."""
    index = item.get("sensorIndex")
    values = {
        round(float(s["setpoint"]), 6)
        for s in context.get("steps") or []
        if s.get("phase") == "AS_FOUND" and s.get("setpoint") is not None and (index is None or s.get("sensorIndex") == index)
    }
    return sorted(values)


def method_and_conditions(
    context: dict[str, Any],
    item: dict[str, Any],
    procedure: dict[str, Any] | None,
    sensor: dict[str, Any] | None,
) -> dict[str, Any]:
    """Metodo (ISO/IEC 17025 § 7.8.2.1 f) e condizioni di misura dalla procedura e dalla sessione."""
    session = context.get("session") or {}
    ref = session.get("procedure") or {}
    procedure = procedure or {}
    code = f"{ref.get('templateId')} v{ref.get('version')}" if ref.get("templateId") is not None else UNKNOWN
    name = procedure.get("name")
    unit = _unit(procedure.get("dsi") or (sensor or {}).get("unit"))
    reference = context.get("reference")
    certificate = context.get("referenceCertificate")

    method = f"Comparison with a reference standard according to the laboratory procedure {code}"
    if name:
        method += f" «{name}»"
    method += f". Reference standard: {_reference_text(reference)}." if reference else "."

    measured = _setpoints(context, item)
    points = measured or [p for p in (_number(v) for v in procedure.get("points") or []) if p is not None]
    conditions: list[str] = []
    if points:
        conditions.append(f"Calibration range: {_fmt(min(points))} {unit} to {_fmt(max(points))} {unit}".replace("  ", " "))
        conditions.append(f"Calibration points: {', '.join(_fmt(p) for p in points)} {unit}".strip())
    stability = procedure.get("stability") or {}
    if stability.get("slopeMax") is not None:
        conditions.append(
            f"Stability criterion: reference drift ≤ {_fmt(stability['slopeMax'])} {_unit(stability.get('dsi'))}"
            f" over {_duration(stability.get('window'))}".replace("  ", " ")
        )
    readings = procedure.get("readings") or {}
    if readings.get("blocks") and readings.get("blockSize"):
        conditions.append(f"Readings per point: {readings['blocks']} blocks of {readings['blockSize']}")
    if "hysteresis" in procedure:
        conditions.append("Points measured rising and falling" if procedure.get("hysteresis") else "Points measured in one direction")
    as_left = (procedure.get("asLeft") or {}).get("points") or []
    if as_left:
        conditions.append(f"As-left verification points: {', '.join(_fmt(p) for p in as_left)} {unit}".strip())
    if reference:
        conditions.append(f"Reference standard: {_reference_text(reference)}, {_reference_uncertainty(certificate, unit)}")

    contributions = [
        f"{c.get('name')}: u = {_fmt(c.get('u'))} {_unit(c.get('dsi'))}".strip()
        for c in procedure.get("methodUncertainty") or []
        if c.get("name")
    ]
    uncertainties = f"Reference standard: {_reference_uncertainty(certificate, unit)}"
    if contributions:
        uncertainties += "; method contributions: " + "; ".join(contributions)
    return {"code": code, "name": name, "method": method, "conditions": conditions, "unit": unit, "starting_uncertainties": uncertainties + "."}


def item_description(item: dict[str, Any], sensor: dict[str, Any] | None) -> dict[str, str]:
    """L'oggetto tarato: il sensore con il suo modello, sulla sua MU."""
    sensor = sensor or {}
    model_name = sensor.get("modelName") or item.get("modelName") or "sensor"
    kind = str(sensor.get("type") or "").strip()
    euid, index = item.get("muExtendedId"), item.get("sensorIndex")
    where = f"MU 0x{int(euid):08X}, sensor {index}" if euid is not None and index is not None else UNKNOWN
    serial = item.get("serialNumber")
    return {
        "item": f"{kind.capitalize()} {model_name}".strip() if kind else model_name,
        "device_type": kind or model_name,
        "manufacturer": sensor.get("manufacturer") or UNKNOWN,
        "model": sensor.get("mpn") or model_name,
        "serial_number": f"{serial} ({where})" if serial else where,
    }


def certificate_input(
    template: dict[str, Any],
    context: dict[str, Any],
    item: dict[str, Any],
    today: date,
    number: str | None = None,
    sensor: dict[str, Any] | None = None,
    procedure: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Il modello con i dati di questa taratura. Non modifica ``template``.

    ``number`` e' il numero riservato da metrology-service per il certificato dell'esemplare.
    Senza (un fit, i cui documenti non si usano, o un job accodato prima della numerazione)
    resta «—», non il numero d'esempio del modello. ``sensor`` e ``procedure`` sono i template
    del registro: senza, oggetto e metodo restano generici, mai quelli d'esempio.
    """
    out = copy.deepcopy(template)
    parts = out["template_parts"]
    calibration = parts["calibration_specific_data"]
    company = parts["company_data"]
    organization = parts["organization_data"]
    method_part = parts["sensor_method_template"]
    pdf = parts.get("pdf_template_data") or {}
    calculated = parts.get("calculated_calibration_values") or {}
    session = context.get("session") or {}
    laboratory = context.get("laboratory") or {}
    certificate_number = number or UNKNOWN

    calibration["certificate_number"] = certificate_number
    calibration["certificate_id"] = certificate_number
    calibration["document_id"] = certificate_number
    calibration["customer"] = customer_block(item.get("customer"))
    # Non c'e' una richiesta d'ordine nel sistema: niente numero, niente data, niente destinatario.
    calibration["request_number"] = UNKNOWN
    calibration["request_date"] = UNKNOWN
    calibration["receiver"] = UNKNOWN
    calibration["asset_id"] = UNKNOWN
    calibration["lab_reference"] = f"Calibration session {session['id']}" if session.get("id") is not None else UNKNOWN
    calibration["issue_date"] = today.isoformat()
    start, end = _day(session.get("startedAt")), _day(session.get("endedAt"))
    if start:
        calibration["measurement_dates"] = start if not end or end == start else f"{start}..{end}"
        # L'esemplare e' a disposizione del laboratorio dall'inizio della sessione.
        calibration["receipt_date"] = start
    else:
        calibration["measurement_dates"] = UNKNOWN
        calibration["receipt_date"] = UNKNOWN
    place = ", ".join(p for p in (laboratory.get("city"), laboratory.get("country")) if p)
    calibration["location"] = place or UNKNOWN
    calibration["environment"] = ambient_conditions(session.get("ambient"))

    # Il laboratorio dall'anagrafica; cio' che non ha (reparto, telefono, sito) resta vuoto, e
    # senza anagrafica nemmeno nome e sede sono quelli del modello.
    company["org_name"] = laboratory.get("name") or UNKNOWN
    town = " ".join(p for p in (laboratory.get("postalCode"), laboratory.get("city")) if p)
    second = ", ".join(p for p in (town, laboratory.get("country")) if p)
    company["address_lines"] = [p for p in (laboratory.get("address"), second) if p]
    company["department"] = ""
    company["phone"] = ""
    company["email"] = ""
    company["website"] = ""
    company["document_id"] = certificate_number
    accreditation = laboratory.get("accreditation")
    company["accreditation_line"] = f"Accredited calibration laboratory: {accreditation}" if accreditation else ""
    organization["accreditation_body"] = (
        f"Certificate issued by the calibration laboratory accredited as {accreditation}."
        if accreditation
        else "Certificate issued under the internal calibration procedure of the laboratory."
    )
    # Il numero da solo va in calibrationLaboratoryCode del DCC, dove chi importa lo cerca.
    organization["accreditation_code"] = laboratory.get("accreditationNumber") or ""

    # Chi ha eseguito e' il tecnico della sessione; chi approva e firma si sa solo dopo, ed e'
    # scritto nel registro del certificato: qui resta vuoto, non un nome d'esempio.
    organization["executed_by"] = session.get("operatorName") or UNKNOWN
    organization["authorised_by"] = ""
    organization["signature_name"] = ""
    organization.pop("resp_persons", None)

    # Oggetto, metodo, condizioni e riferibilita' (ISO/IEC 17025 § 7.8.2.1 f, § 7.8.4.1 b-c).
    described = item_description(item, sensor)
    method_part.update(described)
    how = method_and_conditions(context, item, procedure, sensor)
    trace = traceability(context.get("reference"), context.get("referenceCertificate"))
    method_part["calibration_method"] = how["method"]
    method_part["procedure_code"] = how["code"]
    method_part["measurement_conditions"] = how["conditions"]
    calibration["conditions"] = how["conditions"]
    method_part["starting_uncertainties"] = how["starting_uncertainties"]
    method_part["traceability"] = trace["statement"]
    method_part["traceability_chain_ids"] = trace["chain"]
    method_part["traceability_certificate_ids"] = trace["certificates"]
    method_part["traceability_labs"] = trace["labs"]
    organization["traceability_statement"] = trace["statement"]
    # Corrente di misura e morsetti valgono per un termometro a resistenza letto da noi: qui no.
    method_part["measurement_current"] = UNKNOWN
    method_part["connection_terminals"] = UNKNOWN
    # R25, B e alpha d'esempio di un NTC: il template del sensore non li dichiara.
    method_part["ntc_model"] = {}
    reference_name = _reference_text(context.get("reference"))
    method_part["notes_template"] = [
        "Results refer only to the item identified in this certificate, under the stated conditions.",
        "Uncertainties are evaluated according to JCGM 100:2008 (GUM).",
        "Coverage factor k = 2, coverage probability about 95 %.",
        f"Reference standard: {reference_name}.",
        f"Item under calibration: {described['item']} ({described['manufacturer']}, model {described['model']}), {described['serial_number']}.",
    ]
    calculated["observations"] = [
        "Results refer exclusively to the item identified in this certificate.",
        "Calibration is valid under the declared conditions and on the execution date.",
        f"Reference value T_ref: mean of the corrected readings of the reference standard {reference_name} at each step.",
        f"Indication T_c: reading of the {described['item']} at each step (mean per step).",
        "N is the raw sensor reading in LSB, input of the calibration function.",
        "M_e = T_c - T_ref.",
    ]

    if pdf:
        pdf["intro_text"] = (
            f"This certificate is issued in compliance with the laboratory procedure {how['code']}. The results refer "
            "exclusively to the item identified in this certificate and to the calibration conditions stated in it."
        )
        pdf["footer_left_text"] = f"{company.get('org_name') or UNKNOWN} — Calibration certificate {certificate_number}"
        # La riga della riferibilita' del modello finiva con un «with A.» rimasto a meta'.
        pdf["procedure_text_template"] = (
            "Procedure N. {procedure_code}<br/>Traceability through the reference standards N. {chain_ids}<br/>"
            "with valid calibration certificates N. {cert_ids} issued by {cert_labs}."
        )
        pdf["measurement_note_template"] = ""
        pdf["page4_title"] = "Calibration function"
        # La frase italiana d'esempio dice «lineare» anche per un cubico: la pipeline ha la sua.
        pdf.pop("page4_intro_text", None)
        pdf["notes_lines"] = [
            line
            for line in (
                "Temperatures are expressed in Celsius degrees according to the ITS-90 scale." if how["unit"] == "°C" else None,
                f"Reference value T_ref: mean of the corrected readings of the reference standard {reference_name} at each calibration point.",
                f"T_c: reading of the {described['item']} under calibration at each point.",
                "M_e = T_c - T_ref (signed difference).",
                "Measurement uncertainty U(E) is expanded (k = 2), coverage probability about 95 %.",
            )
            if line
        ]
    return out
