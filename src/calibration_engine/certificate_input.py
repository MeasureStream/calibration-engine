"""I dati amministrativi del certificato: quelli veri al posto degli esempi del modello.

La pipeline di Mario scrive nel DCC e nel PDF cliente, laboratorio, persone e date prendendoli
da ``template_in/certificato_funzione_input.json``, che porta dati di esempio: un cliente di
Brescia, un accreditamento «fake», due persone e delle date di aprile. Qui se ne fa una copia
con cio' che metrology-service sa davvero, e la si passa alla pipeline con ``--cert-input``:

- il cliente dall'anagrafica (lo stesso che il certificato copiera' quando nasce in bozza);
- il laboratorio interno, se l'anagrafica ne ha la sede e l'accreditamento;
- il tecnico della sessione e le date della sessione.

Cio' che il sistema non sa non si inventa: si scrive «—». Il numero del certificato lo riserva
metrology-service quando chiede i documenti e arriva nei parametri del job DOCUMENTS
(``certificateNumbers``, per id dell'esemplare): e' lo stesso della bozza che nascera', e
diventa l'``uniqueIdentifier`` del DCC (ROADMAP_TECNICA § 15).
"""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path
from typing import Any

UNKNOWN = "—"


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


def certificate_input(
    template: dict[str, Any],
    context: dict[str, Any],
    item: dict[str, Any],
    today: date,
    number: str | None = None,
) -> dict[str, Any]:
    """Il modello con i dati di questa taratura. Non modifica ``template``.

    ``number`` e' il numero riservato da metrology-service per il certificato dell'esemplare.
    Senza (un fit, i cui documenti non si usano, o un job accodato prima della numerazione)
    resta «—», non il numero d'esempio del modello.
    """
    out = copy.deepcopy(template)
    parts = out["template_parts"]
    calibration = parts["calibration_specific_data"]
    company = parts["company_data"]
    organization = parts["organization_data"]
    session = context.get("session") or {}
    laboratory = context.get("laboratory") or {}

    calibration["certificate_number"] = number or UNKNOWN
    calibration["certificate_id"] = number or UNKNOWN
    calibration["customer"] = customer_block(item.get("customer"))
    # Non c'e' una richiesta d'ordine nel sistema: niente numero, niente data, niente destinatario.
    calibration["request_number"] = UNKNOWN
    calibration["request_date"] = UNKNOWN
    calibration["receiver"] = UNKNOWN
    calibration["issue_date"] = today.isoformat()
    start, end = _day(session.get("startedAt")), _day(session.get("endedAt"))
    if start:
        calibration["measurement_dates"] = start if not end or end == start else f"{start}..{end}"
        # L'esemplare e' a disposizione del laboratorio dall'inizio della sessione.
        calibration["receipt_date"] = start
    place = ", ".join(p for p in (laboratory.get("city"), laboratory.get("country")) if p)
    calibration["location"] = place or UNKNOWN

    if laboratory.get("name"):
        company["org_name"] = laboratory["name"]
    if laboratory.get("address"):
        town = " ".join(p for p in (laboratory.get("postalCode"), laboratory.get("city")) if p)
        second = ", ".join(p for p in (town, laboratory.get("country")) if p)
        company["address_lines"] = [p for p in (laboratory["address"], second) if p]
    accreditation = laboratory.get("accreditation")
    company["accreditation_line"] = f"Accredited calibration laboratory: {accreditation}" if accreditation else ""
    organization["accreditation_body"] = (
        f"Certificate issued by the calibration laboratory accredited as {accreditation}."
        if accreditation
        else "Certificate issued under the internal calibration procedure of the laboratory."
    )

    # Chi ha eseguito e' il tecnico della sessione; chi approva e firma si sa solo dopo, ed e'
    # scritto nel registro del certificato: qui resta vuoto, non un nome d'esempio.
    organization["executed_by"] = session.get("operatorName") or UNKNOWN
    organization["authorised_by"] = ""
    organization["signature_name"] = ""
    organization.pop("resp_persons", None)
    return out
