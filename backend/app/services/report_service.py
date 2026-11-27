from functools import lru_cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

NAMES = {"selection_gap": "Selection gap", "selection_ratio": "Between-groups selection ratio",
         "equalized_odds": "Equalized-odds gap", "precision_gap": "Predictive-parity gap",
         "tpr_gap": "True-positive-rate gap", "fpr_gap": "False-positive-rate gap"}
MODE = {"outcomes": "Dataset outcomes", "decisions": "Existing decisions or scores", "baseline": "Trained baseline"}


@lru_cache(maxsize=1)
def font_name():
    choices = [
        Path("C:/Windows/Fonts/arial.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path(__import__("reportlab").__file__).parent / "fonts" / "Vera.ttf",
    ]
    chosen = next(path for path in choices if path.is_file())
    pdfmetrics.registerFont(TTFont("ParityText", str(chosen)))
    for font in ("STSong-Light", "HeiseiMin-W3", "HYSMyeongJo-Medium"):
        pdfmetrics.registerFont(UnicodeCIDFont(font))
    return "ParityText"


def markup(value):
    value = str(value)
    active = font_name()
    text = []
    for char in value:
        point = ord(char)
        if 0x3040 <= point <= 0x30FF:
            font = "HeiseiMin-W3"
        elif 0xAC00 <= point <= 0xD7AF:
            font = "HYSMyeongJo-Medium"
        elif 0x3400 <= point <= 0x9FFF:
            font = "STSong-Light"
        else:
            font = font_name()
        if font != active:
            if active != font_name():
                text.append("</font>")
            if font != font_name():
                text.append(f'<font name="{font}">')
            active = font
        text.append(escape(char) if point >= 32 else " ")
    if active != font_name():
        text.append("</font>")
    return "".join(text)


def format_metric(key, value):
    if value is None:
        return "Unavailable"
    return f"{value:.3f}" if key == "selection_ratio" else f"{value * 100:.1f} pp"


def count_rate(metric):
    if metric["value"] is None:
        return f"{metric['numerator']}/{metric['denominator']} (unavailable: {metric['reason']})"
    result = f"{metric['numerator']}/{metric['denominator']} ({metric['value'] * 100:.1f}%)"
    ci = metric.get("interval")
    if ci:
        result += f"; CI {ci['lower'] * 100:.1f}–{ci['upper'] * 100:.1f}%" if ci["stable"] else "; unstable CI"
    return result


def generate_pdf_report(snapshot):
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, title="Parity audit report", author="Parity",
                                 leftMargin=38, rightMargin=38, topMargin=38, bottomMargin=36)
    body = ParagraphStyle("body", fontName=font_name(), fontSize=8, leading=11, alignment=TA_LEFT, splitLongWords=True)
    heading = ParagraphStyle("heading", parent=body, fontSize=13, leading=17, spaceBefore=12, spaceAfter=5)
    parts = []

    def line(text, style=body):
        parts.append(Paragraph(markup(text), style))

    def table(headers, rows, widths):
        entries = [[Paragraph(markup(value), body) for value in row] for row in [headers, *rows]]
        content = LongTable(entries, colWidths=widths, repeatRows=1, splitByRow=1, splitInRow=1)
        content.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCEAFE")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 6),
        ]))
        parts.append(content)
        parts.append(Spacer(1, 8))

    config = snapshot.get("configuration")
    results = snapshot["results"]
    line("Parity audit report" + (f" · {MODE[config['mode']]}" if config else ""), heading)
    line("Analysis ID " + snapshot["analysis_id"])
    line("Audit time " + (snapshot["created_at"] or "Unavailable"))
    line("Export time " + snapshot["exported_at"])
    line("Dataset " + snapshot["filename"])
    if not config:
        line(snapshot["legacy_note"])
        line("Historical risk score " + str(results.get("bias_risk_score", "Unavailable")))
        for attribute, details in (results.get("group_metrics") or {}).items():
            line(attribute, heading)
            for group, values in (details.get("groups", {}) if isinstance(details, dict) else {}).items():
                line(f"{group}: {values}")
        if snapshot.get("explanation"):
            line(snapshot["explanation"])
        document.build(parts)
        return buffer.getvalue()

    line(f"Event: {config['event_name']} ({config['event_direction']})")
    line(f"Input SHA-256: {snapshot['input_fingerprint']}")
    line(f"Outcome: {config['outcome_column'] or 'unavailable'}; positive label: {config['positive_label'] or 'unavailable'}")
    if config["prediction_column"]:
        line(f"Decision: {config['prediction_column']}; positive label: {config['decision_positive_label'] or config['positive_label']}")
    if config["score_column"]:
        line(f"Score: {config['score_column']}; cutoff {config['score_direction']} {config['score_threshold']}")
    method, population = results["method"], results["population"]
    line(f"{method['prediction_source']}; evaluation: {method['evaluation']}; seed: {method['seed']}; engine {method['engine']}.")
    line(f"Input {population['input_rows']}; retained {population['retained_rows']}; train {population['training_rows']}; "
         f"evaluate {population['evaluation_rows']}; paired truth {population['matched_truth_rows']}; "
         f"unpaired decisions {population['missing_truth_pairs']}.")
    line(f"Exclusions: {population['exclusions']}; unknown group policy: {config['unknown_groups']}; "
         f"minimum support: {config['minimum_support']}.")
    line("Accuracy " + count_rate(results["accuracy"]))
    line(f"Uncertainty: {method['intervals']['method']} (95%, {method['intervals']['replicates']} draws). {method['intervals']['limitations']}")
    provenance = snapshot.get("provenance") or {}
    line("Provenance: " + "; ".join(str(provenance[key]) for key in (
        "kind", "version", "source", "cohort", "transformation", "redistribution",
    ) if provenance.get(key)))
    for warning in results["warnings"]:
        line(warning)
    for attribute in results["attributes"]:
        line(attribute["label"], heading)
        line(f"{attribute['evaluated_rows']} evaluation rows. Named reference: {attribute['reference_group'] or 'unavailable'}.")
        for key, metric in attribute["metrics"].items():
            coverage = ", ".join(metric["unavailable_groups"])
            pair = f" ({metric['pair'][0]} vs {metric['pair'][1]})" if metric["pair"] else ""
            reason = f" {metric['reason']}" if metric["reason"] else ""
            ci = metric.get("interval")
            uncertainty = ""
            if ci:
                uncertainty = (f" 95% interval {format_metric(key, ci['lower'])} to {format_metric(key, ci['upper'])}."
                               if ci["stable"] else f" Unstable interval ({ci['undefined']} of {ci['replicates']} draws undefined).")
            line(f"{NAMES[key]}: {format_metric(key, metric['value'])}{pair}.{reason}{uncertainty}" +
                 (f" Unavailable groups: {coverage}." if coverage else ""))
        body_rows = []
        for group, row in attribute["groups"].items():
            rates = row["rates"]
            label = f"{group} (n={row['count']})"
            confusion = row["confusion"]
            if confusion:
                label += " // " + ", ".join(f"{key.upper()} {value}" for key, value in confusion.items())
            ratio = row["reference_ratio"]
            label += f" // Reference ratio {format_metric('selection_ratio', ratio['value'])}"
            body_rows.append([label, *(count_rate(rates[key]) for key in ("selection_rate", "outcome_rate", "tpr", "fpr", "precision"))])
        table(["Group", "Event", "Observed", "TPR", "FPR", "Precision"], body_rows, [112, 84, 81, 81, 81, 80])
    line("Screening settings", heading)
    for check in results["screening"]:
        key = check["metric"]
        line(f"{NAMES[key]} {check['direction']} {format_metric(key, check['threshold'])}: {check['status']} "
             f"({check['scope'] or 'unavailable'}). {check['source']}. {check['limitation']}")
    line(f"Heuristic v{results['risk_heuristic']['version']}: {results['bias_risk_score']}; {results['risk_heuristic']['method']}")
    if results["feature_evidence"]:
        line(results["feature_evidence"]["method"], heading)
        line(f"Optional SHAP {results['feature_evidence']['shap_status']}")
        for feature in results["feature_evidence"]["importance"]:
            line(f"{feature['feature']}: {feature['value']:.6f}")
    if results["proxy_evidence"]:
        line("Proxy screening", heading)
        for evidence in results["proxy_evidence"]:
            line(f"{evidence['feature']} / {evidence['attribute']}: {evidence['method']}; n={evidence['n']}; "
                 f"{evidence['value'] if evidence['value'] is not None else evidence['reason']}.")
    explanation = results.get("explanation")
    if explanation:
        line("Explanation", heading)
        line(f"{explanation['provider']} · version {explanation['version']}" + (f" · {explanation['model']}" if explanation["model"] else ""))
        line(explanation["text"])
        if explanation.get("reference_index_version"):
            line(f"Method references: index version {explanation['reference_index_version']}.")
        for source in explanation["references"]:
            line(f"{source['title']} ({source['date']}), {source['section']}. {source['url']}")
    document.build(parts)
    return buffer.getvalue()
