"""Build the paper's LaTeX figures and tables from saved results only.

    python code/analysis/make_latex.py            # write .tex files
    python code/analysis/make_latex.py --compile  # also compile each figure to PDF and 300-dpi PNG

Writes paper/latex/figures/fig*.tex (standalone pgfplots/TikZ) and paper/latex/tables/tab*.tex
(booktabs). PNGs are for the Word manuscript.
All figure text is 9 pt (\small in a 10 pt standalone document). build_manuscript.py inserts each PNG at its
natural width, so the text stays 9 pt on the Word page (the template asks for 9 to 10 pt axis labels). Palette: categorical slots 1 to 4 of
the dataviz reference palette (validated for colour-vision deficiency); every figure also prints
values or uses marker shapes, so no information depends on colour alone.
"""
import csv
import json
from pathlib import Path
import subprocess
import sys

STUDY = Path(__file__).resolve().parents[2]
OUT = STUDY / "paper" / "latex"
MAIN, HOLD = STUDY / "results" / "main", STUDY / "results" / "holdout"
MODELS = ("gemma", "qwen", "aya")
LANGS = ("en", "fr", "ar", "de", "es")
LANG_NAMES = {"en": "English", "fr": "French", "ar": "Arabic", "de": "German", "es": "Spanish"}
MIKTEX = Path.home() / "AppData/Local/Programs/MiKTeX/miktex/bin/x64"

PREAMBLE = r"""\documentclass[border=4pt]{standalone}
\usepackage{mathptmx}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\usetikzlibrary{positioning,arrows.meta,shapes.geometric}
\definecolor{s1}{HTML}{2A78D6}\definecolor{s2}{HTML}{EB6834}\definecolor{s3}{HTML}{1BAF7A}\definecolor{s4}{HTML}{EDA100}
\definecolor{ink}{HTML}{2B2B28}\definecolor{muted}{HTML}{8A897F}\definecolor{grid}{HTML}{E4E3DD}
\pgfplotsset{every axis/.append style={axis line style={muted}, tick style={muted}, tick label style={font=\small, text=ink},
  label style={font=\small, text=ink}, major grid style={grid}, legend style={font=\small, draw=none, fill=none}}}
\begin{document}
"""


def rows(path):
    with path.open(encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def metric(data, method, part, measure, lang="all"):
    return next(r for r in data if (r["method"], r["part"], r["lang"], r["topic"], r["self_mark"], r["measure"])
                == (method, part, lang, "all", "all", measure))


def f(value, digits=1):
    return f"{float(value):.{digits}f}"


def signed(value, digits=1):
    """A figure value with a true minus sign."""
    text = f"{float(value):.{digits}f}"
    return f"$-${text[1:]}" if text.startswith("-") else text


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


# ---------- figures ----------

def fig_markers():
    return PREAMBLE + r"""\begin{tikzpicture}[font=\small, node distance=7mm and 9mm,
  box/.style={draw=ink, rounded corners=2pt, align=center, inner sep=4pt, text width=30mm},
  res/.style={draw=ink, rounded corners=2pt, align=center, inner sep=3pt, text width=25mm, fill=grid},
  arr/.style={-{Stealth[length=2mm]}, ink}]
\node[box] (ans) {Answer + Mintaka key\\(Wikidata entry)};
\node[box, below=of ans, text width=38mm] (look) {\textbf{Name check (M2)}\\look the answer up among\\saved Wikidata names};
\node[res, below left=9mm and -4mm of look] (acc) {\textbf{Accept}\\matches the key's\\entry only};
\node[res, below=9mm of look] (rej) {\textbf{Reject}\\matches one other\\entry only};
\node[res, below right=9mm and -4mm of look] (und) {\textbf{Undecided}\\no match, or\\several entries};
\node[box, below=9mm of und, text width=26mm] (model) {\textbf{Model marker (M3)}\\correct / wrong / unsure};
\draw[arr] (ans) -- (look);
\draw[arr] (look) -- (acc); \draw[arr] (look) -- (rej); \draw[arr] (look) -- (und);
\draw[arr] (und) -- (model);
\node[font=\small, text=muted, align=left, anchor=west] at ([xshift=-50mm]model.west) {M4 (names first) = M2, then M3\\only for undecided answers.\\M3 alone marks every answer.};
\end{tikzpicture}
\end{document}
"""


def fig_difficult():
    rates = json.loads((STUDY / "results" / "revision_numbers.json").read_text(encoding="utf-8"))["N5_difficult_rates"]
    methods = [("m1", "M1 text rule"), ("m2:exact", "M2 exact"), ("m2:rules_v1", "M2 simplified"),
               ("m3:gemma", "M3 Gemma"), ("m3:qwen", "M3 Qwen"), ("m3:aya", "M3 Aya"),
               ("m4:gemma", "M4 Gemma"), ("m4:qwen", "M4 Qwen"), ("m4:aya", "M4 Aya")]
    coords, labels = [], []
    for i, (method, name) in enumerate(reversed(methods)):
        est, lo, hi = rates[method]["lookalike_accept"]
        coords.append(f"({est:.2f},{i}) += ({hi - est:.2f},0) -= ({est - lo:.2f},0)")
        labels.append(f"\\node[anchor=west, font=\\small, text=ink] at (axis cs:{hi + 1.2:.2f},{i}) {{{est:.1f}}};")
    ticks = ",".join("{" + name + "}" for _, name in reversed(methods))
    return PREAMBLE + r"""\begin{tikzpicture}
\begin{axis}[width=12cm, height=8cm, xbar, bar width=8pt, xmin=0, xmax=70, ytick={0,...,8},
  yticklabels={""" + ticks + r"""}, y dir=normal, xmajorgrids, xlabel={Wrong look-alikes accepted per 100 look-alikes (95\% interval)},
  ylabel={Marker},
  enlarge y limits=0.07]
\addplot[fill=s1, draw=none, error bars/.cd, x dir=both, x explicit, error bar style={ink}] coordinates {""" + " ".join(coords) + r"""};
""" + "\n".join(labels) + r"""
\end{axis}
\end{tikzpicture}
\end{document}
"""


def fig_h1():
    h1 = rows(MAIN / "h1_comparison.csv")
    confirm = rows(HOLD / "followup_confirm.csv")
    entries = []
    for model in MODELS:
        for part, label in (("A", "Part A"), ("B", "Part B")):
            r = next(x for x in h1 if (x["part"], x["model"], x["measure"]) == (part, model, "extra_wrong_approvals"))
            entries.append((f"{model.capitalize()}, {label}", r))
        r = next(x for x in confirm if (x["test"], x["group"], x["measure"]) == ("H1_replication", model, "extra_wrong_approvals"))
        entries.append((f"{model.capitalize()}, held-out", r))
    marks = {"Part A": "*", "Part B": "square*", "held-out": "triangle*"}
    plots = []
    for kind, colour in (("Part A", "s1"), ("Part B", "s2"), ("held-out", "s3")):
        pts = [f"({float(r['estimate']):.3f},{i}) += ({float(r['upper']) - float(r['estimate']):.3f},0) -= ({float(r['estimate']) - float(r['lower']):.3f},0)"
               for i, (name, r) in enumerate(entries) if name.endswith(kind)]
        plots.append(f"\\addplot[only marks, mark={marks[kind]}, mark size=2.6pt, color={colour}, error bars/.cd, x dir=both, x explicit, "
                     f"error bar style={{color={colour}, line width=0.9pt}}] coordinates {{{' '.join(pts)}}};\n\\addlegendentry{{{'Main, ' + kind if kind != 'held-out' else 'Held-out questions'}}}")
    colours = {"Part A": "s1", "Part B": "s2", "held-out": "s3"}
    values = [f"\\node[anchor=south, font=\\small, text={colours[name.split(', ')[1]]}, fill=white, inner sep=1pt, yshift=3pt] "
              f"at (axis cs:{float(r['estimate']):.3f},{i}) {{{signed(r['estimate'], 2)}}};"
              for i, (name, r) in enumerate(entries)]
    ticks = ",".join("{" + name + "}" for name, _ in entries)
    return PREAMBLE + r"""\begin{tikzpicture}
\begin{axis}[width=12cm, height=8.6cm, xmin=-5.5, xmax=1.8, ytick={0,...,8}, yticklabels={""" + ticks + r"""},
  y dir=reverse, xmajorgrids, xlabel={Extra wrong approvals of M4 over M3, per 100 answers (95\% interval)},
  ylabel={Model and data set},
  legend style={at={(0.5,1.02)}, anchor=south, legend columns=3}, legend cell align=left, enlarge y limits=0.08, clip=false]
\draw[ink, dashed, line width=0.8pt] (axis cs:1,-0.6) -- (axis cs:1,8.6);
\node[font=\small, text=ink, anchor=west, inner sep=1pt, align=left] at (axis cs:1.05,-0.2) {limit\\+1.0};
\draw[muted, line width=0.6pt] (axis cs:0,-0.6) -- (axis cs:0,8.6);
""" + "\n".join(plots) + "\n" + "\n".join(values) + r"""
\end{axis}
\end{tikzpicture}
\end{document}
"""


def fig_errors():
    confirm = rows(HOLD / "followup_confirm.csv")
    counts = json.loads(next(r for r in confirm if (r["test"], r["group"], r["measure"]) == ("H4a", "all", "type_counts"))["estimate"])
    names = [("same_kind", "Other entry of the same kind"), ("key_doubt", "Doubtful key"), ("invented", "Invented name"),
             ("related", "Related entry"), ("lookalike", "Look-alike name"), ("hedge", "Hedge (two answers)")]
    coords = [f"({counts.get(k, 0)},{i})" for i, (k, _) in enumerate(reversed(names))]
    labels = [f"\\node[anchor=west, font=\\small, text=ink] at (axis cs:{counts.get(k, 0) + 0.8},{i}) {{{counts.get(k, 0)}}};"
              for i, (k, _) in enumerate(reversed(names))]
    return PREAMBLE + r"""\begin{tikzpicture}
\begin{axis}[width=11.5cm, height=6.2cm, xbar, bar width=9pt, xmin=0, xmax=52, ytick={0,...,5}, ylabel={Error type},
  yticklabels={""" + ",".join("{" + n + "}" for _, n in reversed(names)) + r"""}, xmajorgrids,
  xlabel={Wrong answers accepted by at least one model marker (held-out questions, $n=""" + str(sum(counts.values())) + r"""$)},
  enlarge y limits=0.1]
\addplot[fill=s1, draw=none] coordinates {""" + " ".join(coords) + r"""};
""" + "\n".join(labels) + r"""
\end{axis}
\end{tikzpicture}
\end{document}
"""


def fig_shared():
    h2 = rows(MAIN / "followup_h2prime.csv") + rows(HOLD / "followup_h2prime.csv")

    def get(run, lang, field="several_exact_share", measure="answers"):
        return float(next(x for x in h2 if (x["run"], x["measure"], x["lang"]) == (run, measure, lang))[field])
    plots = []
    for run, colour, mark, name in (("main", "s1", "", "Main run answers"), ("holdout", "s2", "", "Held-out answers")):
        pts = " ".join(f"({LANG_NAMES[l]},{get(run, l):.0f})" for l in LANGS)
        plots.append(f"\\addplot[fill={colour}, draw=none] coordinates {{{pts}}};\n\\addlegendentry{{{name}}}")
    pts = " ".join(f"({LANG_NAMES[l]},{get('main', l, measure='key_names_shared'):.0f})" for l in LANGS)
    plots.append(f"\\addplot[fill=s3, draw=none] coordinates {{{pts}}};\n\\addlegendentry{{Key entries (eligible pool)}}")
    return PREAMBLE + r"""\begin{tikzpicture}
\begin{axis}[width=13.5cm, height=6.8cm, ybar=2pt, bar width=11pt, ymin=0, ymax=105, xlabel={Language}, symbolic x coords={""" + ",".join(LANG_NAMES[l] for l in LANGS) + r"""},
  xtick=data, ymajorgrids, ylabel={\% with a name shared by another entry}, legend style={at={(0.5,1.03)}, anchor=south, legend columns=3},
  enlarge x limits=0.12, area legend, nodes near coords, every node near coord/.append style={font=\small, text=ink}]
""" + "\n".join(plots) + r"""
\end{axis}
\end{tikzpicture}
\end{document}
"""


def fig_keytest():
    extra = rows(MAIN / "key_and_wording_tests.csv")

    def get(method, test):
        return next(r for r in extra if (r["method"], r["lang"], r["test"]) == (method, "all", test))
    plots = []
    for test, colour, name in (("follows_swapped_key", "s1", "Follows a swapped key"), ("correct_without_key", "s2", "Right verdict with no key")):
        pts = []
        for model in MODELS:
            r = get(f"m3:{model}", test)
            est = float(r["estimate"])
            pts.append(f"({model.capitalize()},{est:.1f}) += (0,{float(r['upper']) - est:.1f}) -= (0,{est - float(r['lower']):.1f})")
        plots.append(f"\\addplot[fill={colour}, draw=none, error bars/.cd, y dir=both, y explicit, error bar style={{ink}}] coordinates {{{' '.join(pts)}}};\n\\addlegendentry{{{name}}}")
    # With ybar=2pt and two 16 pt bars, each bar centre sits 9 pt either side of its tick.
    values = []
    for test, shift in (("follows_swapped_key", -9), ("correct_without_key", 9)):
        for model in MODELS:
            r = get(f"m3:{model}", test)
            values.append(f"\\node[anchor=south, font=\\small, text=ink, inner sep=1pt] at "
                          f"([xshift={shift}pt]axis cs:{model.capitalize()},{float(r['upper']):.1f}) {{{float(r['estimate']):.0f}}};")
    return PREAMBLE + r"""\begin{tikzpicture}
\begin{axis}[width=10.5cm, height=6.8cm, ybar=2pt, bar width=16pt, ymin=0, ymax=100, symbolic x coords={Gemma,Qwen,Aya}, xtick=data,
  ymajorgrids, xlabel={Model marker (M3)}, ylabel={Per 100 key-test answers (95\% interval)}, legend style={at={(0.5,1.03)}, anchor=south, legend columns=2},
  enlarge x limits=0.25, area legend]
""" + "\n".join(plots) + "\n" + "\n".join(values) + r"""
\end{axis}
\end{tikzpicture}
\end{document}
"""


# ---------- tables ----------
# Cells are plain Unicode text; render() writes a LaTeX tabular (for the xelatex preview) and a
# Markdown pipe table (for the Word manuscript). A row ("SECTION", text) is a full-width subheading.

def tex_cell(text):
    text = str(text).replace("&", r"\&").replace("%", r"\%")
    return text.replace("≤", r"$\le$").replace("<", r"$<$").replace("′", r"$'$")


def render(colspec, header, body, note=""):
    n = len(header)
    tex = [f"\\begin{{tabular}}{{{colspec}}}", r"\toprule", " & ".join(tex_cell(h) for h in header) + r" \\", r"\midrule"]
    import re
    kinds = re.findall(r"[lcr]|p\{[^}]*\}", colspec)
    align = {"l": ":---", "c": ":---:", "r": "---:"}
    md = ["| " + " | ".join(header) + " |", "|" + "|".join(align.get(k[0], ":---") for k in kinds) + "|"]
    for row in body:
        if row[0] == "SECTION":
            tex.append(f"\\multicolumn{{{n}}}{{l}}{{\\textit{{{tex_cell(row[1])}}}}} \\\\")
            md.append("| *" + row[1] + "* |" + " |" * (n - 1))
        else:
            tex.append(" & ".join(tex_cell(c) for c in row) + r" \\")
            md.append("| " + " | ".join(str(c) for c in row) + " |")
    tex += [r"\bottomrule", r"\end{tabular}"]
    if note:
        tex.append(r"\par\smallskip\parbox{0.95\linewidth}{\footnotesize\textit{Note.} " + tex_cell(note) + "}")
        md += ["", "*Note.* " + note]
    return "\n".join(tex) + "\n", "\n".join(md) + "\n"


def rng(r, digits=1):
    text = f"{f(r['estimate'], digits)} ({f(r['lower'], digits)} to {f(r['upper'], digits)})"
    return text.replace("-0.00", "0.00").replace("-", "−")


MARKER_NAMES = {"m1": "M1 text rule", "m2:exact": "M2 exact", "m2:rules_v1": "M2 simplified",
                "m3:gemma": "M3 Gemma", "m3:qwen": "M3 Qwen", "m3:aya": "M3 Aya",
                "m4:gemma": "M4 Gemma", "m4:qwen": "M4 Qwen", "m4:aya": "M4 Aya"}


def tab_design():
    sample = rows(STUDY / "data" / "frozen" / "test_sample.csv")
    hold = rows(STUDY / "data" / "frozen" / "holdout_sample.csv")
    hold_ids = {h["id"] for h in hold}
    difficult = [json.loads(line) for line in (STUDY / "data" / "frozen" / "difficult.jsonl").open(encoding="utf-8")]
    sheet = rows(STUDY / "review" / "sheet_main.csv")
    follow = rows(STUDY / "review" / "sheet_followup.csv")
    second = rows(STUDY / "review" / "second_grader_main.csv")
    grader_a = {r["item_id"]: r["true_grade"] for r in sheet}
    agree = sum(grader_a[r["item_id"]] == r["true_grade"] for r in second)
    part = {p: sum(r["part"] == p for r in sample) for p in ("A", "B")}
    hold_ans = sum(r["item_id"].split(":")[0] in hold_ids for r in follow)
    body = [
        ["Questions", "Mintaka test split; books, geography, films; English, French, Arabic, German, Spanish"],
        ["Main sample", f"{len(sample)} questions (Part A {part['A']} by hard-name rules, Part B {part['B']} random), {5 * len(sample):,} answers"],
        ["Held-out questions", f"{len(hold)} questions not used in the main run, {5 * len(hold):,} answers (follow-up test)"],
        ["Writers", "Gemma 4 12B, Qwen 3.5 9B, Aya Expanse 8B; one writer per question for all five languages"],
        ["Markers", "M1 text rule; M2 Wikidata name check (exact, simplified); M3 each model marks every answer; M4 M2 then M3"],
        ["Difficult set", f"{len(difficult)} constructed answers ({sum(r['source'] == 'dif-alt' for r in difficult)} other names, "
                          f"{sum(r['source'] == 'dif-look' for r in difficult)} look-alikes); "
                          f"{sum(r['key_test'] for r in difficult)} in the key and wording tests"],
        ["True grades, main run", f"{len(sheet)} weighted review answers (main reviewer, blind); second reviewer on {len(second)}, "
                                  f"agreement {agree} of {len(second)}"],
        ["True grades, follow-up", f"{len(follow)} answers: every held-out answer that any marker accepted ({hold_ans}, "
                                   f"second reviewer) and every ungraded main-run name-check acceptance ({len(follow) - hold_ans}, main reviewer)"],
        ["Rechecks, follow-up", "Third reviewer, blind: " + "; ".join(
            f"{v['agree']} of {v['n']} {'second-reviewer' if k.startswith('A') else 'main-reviewer'} grades"
            for k, v in json.loads((HOLD / "followup_recheck.json").read_text(encoding="utf-8")).items())],
    ]
    return render("p{3.4cm}p{11cm}", ["Element", "Description"], body)


def tab_natural():
    data = rows(MAIN / "marker_metrics.csv")
    exact = json.loads((STUDY / "results" / "revision_numbers.json").read_text(encoding="utf-8"))["N3_natural_exact"]
    body = []
    for part in ("A", "B"):
        body.append(["SECTION", f"Part {part} ({'hard-name rules' if part == 'A' else 'random'})"])
        for method, name in MARKER_NAMES.items():
            e = exact[f"{part}:{method}"]
            body.append([name, rng(metric(data, method, part, "wrong_accepted")), rng(metric(data, method, part, "correct_rejected")),
                         f"{e['undecided_pct']:.1f}", f"{e['calls_per100']:.1f}"])
    return render("lcccc", ["Marker", "Wrong accepted", "Correct rejected", "Undecided", "Model calls"], body,
                  "Per 100 natural answers. Wrong accepted and correct rejected are weighted estimates from the 300-answer review "
                  "sample, with 95% bootstrap intervals over questions in brackets. Undecided and model calls are exact counts over all "
                  "1,500 (Part A) and 1,000 (Part B) answers.")


def tab_difficult():
    rates = json.loads((STUDY / "results" / "revision_numbers.json").read_text(encoding="utf-8"))["N5_difficult_rates"]

    def show(v):
        return rng({"estimate": v[0], "lower": v[1], "upper": v[2]})
    body = [[name, show(rates[m]["lookalike_accept"]), show(rates[m]["correct_reject"]), show(rates[m]["undecided"]),
             show(rates[m]["calls_per100"])] for m, name in MARKER_NAMES.items()]
    return render("lcccc", ["Marker", "Look-alikes accepted", "Correct names rejected", "Undecided", "Model calls"], body,
                  "Look-alikes accepted per 100 look-alikes (150) and correct names rejected per 100 correct names (150); undecided "
                  "answers and model calls per 100 of all 300 constructed answers. 95% bootstrap intervals over the 84 questions in brackets.")


def tab_tests():
    h1 = rows(MAIN / "h1_comparison.csv")
    confirm = rows(HOLD / "followup_confirm.csv")
    extra = rows(MAIN / "key_and_wording_tests.csv")

    def get(test, group, measure):
        return next(x for x in confirm if (x["test"], x["group"], x["measure"]) == (test, group, measure))
    body = []
    for part in ("A", "B"):
        for model in MODELS:
            r = next(x for x in h1 if (x["part"], x["model"], x["measure"]) == (part, model, "extra_wrong_approvals"))
            s = next(x for x in h1 if (x["part"], x["model"], x["measure"]) == (part, model, "model_calls_saved"))
            exact = json.loads((STUDY / "results" / "revision_numbers.json").read_text(encoding="utf-8"))["M7_exact_coverage"]
            body.append([f"H1, Part {part}, {model.capitalize()}", rng(r, 2), f(exact[part][model]["saved_per100"]), "upper ≤ 1.0",
                         "yes" if r["passes_prespecified_rule"] == "True" else "no"])
    rev = json.loads((STUDY / "results" / "revision_numbers.json").read_text(encoding="utf-8"))
    acc = rev["M1_main_m2_acceptances"]
    exact_extra = rev["M1_exact_extra_wrong_approvals"]
    body.append([f"H1, main run, all {acc['n']} acceptances (exact)",
                 f"{sum(v for k, v in exact_extra.items() if k.startswith('main'))} for every model", "", "upper ≤ 1.0", "yes"])
    for model in MODELS:
        r, s = get("H1_replication", model, "extra_wrong_approvals"), get("H1_replication", model, "model_calls_saved")
        body.append([f"H1, held-out, {model.capitalize()}", rng(r, 2), f(s["estimate"]), "upper ≤ 1.0",
                     "yes" if r["passes"] == "True" else "no"])
    p = get("H1prime", "confirmatory_pool", "wrong_share_of_acceptances")
    body.append([f"H4, wrong share of {p['n']} name-check acceptances (%)", f"{f(p['estimate'], 2)}; bound {f(p['upper'], 2)}", "",
                 "bound ≤ 1.00", "yes" if p["passes"] == "True" else "no"])
    for m in MODELS:
        r = next(x for x in extra if (x["method"], x["lang"], x["test"]) == (f"m3:{m}", "all", "follows_swapped_key"))
        body.append([f"H3, M3 {m.capitalize()} follows swapped key (%)", rng(r, 0), "", "no numeric rule", "no"])
    a = get("H4a", "all", "lookalike_share")
    body.append(["H5, look-alike share of errors (%)", rng(a), "", "upper < 25", "yes" if a["passes"] == "True" else "no"])
    b = get("H4b", "pooled", "ambiguous_minus_clear_wrong_accepted")
    body.append(["H6, ambiguous minus clear, pooled (per 100)", rng(b, 2), "", "upper < +2.0", "yes" if b["passes"] == "True" else "no"])
    for m in MODELS:
        d = rev["M3_h4b_detail"][f"all:{m}"]
        body.append([f"H6, {m.capitalize()} (per 100)", rng({"estimate": d["estimate"], "lower": d["lower"], "upper": d["upper"]}, 2),
                     "", "reported, no rule", ""])
    return render("lcccc", ["Test", "Estimate (95% interval)", "Calls saved", "Rule", "Supported"], body,
                  "Extra wrong approvals are M4 minus M3 with the same model, per 100 answers, with 95% intervals. Calls saved are exact "
                  "counts over all answers. H1 to H3 were set before the main run; H4 to H6 and the held-out H1 test were set before "
                  "any answer to the held-out questions existed. H2 and H3 had no numeric rule; H2 is assessed in the text.")


def tab_deviations():
    body = [
        ["Main-run true grades set by two independent graders (design)",
         "The main reviewer set the grades; a second reviewer graded a seeded 50", "Decision made before the main run"],
        ["Difficult set: the same questions in all five languages (design)",
         "Each language filled from its own development questions (84 in all)",
         "Only 1 of 48 questions had a usable pair in all five languages"],
        ["Held-out true grades by the main reviewer (follow-up plan)", "The second reviewer, same rules; a script enforced the key-entry rule (2 changes)",
         "The main reviewer was unavailable"],
        ["Error types by a second pass of the main reviewer (follow-up plan)", "The second reviewer, same codebook", "The main reviewer was unavailable"],
        ["Recheck: the second reviewer on a seeded 50 of all follow-up grades (follow-up plan)",
         "A third reviewer on a seeded 50 of the second reviewer's grades and a seeded 50 of the main reviewer's grades",
         "The second reviewer had become the held-out reviewer, so a third reviewer was needed"],
        ["Key-following analysis: resampling by key-test pair (follow-up plan)", "Pairs from the same Mintaka question grouped and resampled by question",
         "Some pairs share a question; the plans resample whole questions elsewhere"],
    ]
    return render("p{5cm}p{6cm}p{3.6cm}", ["Planned", "Done", "Reason"], body)


def tab_errors():
    confirm = rows(HOLD / "followup_confirm.csv")
    counts = {r["group"]: json.loads(r["estimate"]) for r in confirm if r["test"] == "H4a" and r["measure"] == "type_counts"}
    types = ("same_kind", "key_doubt", "invented", "related", "lookalike", "hedge")
    head = ["Language", "Same kind", "Doubtful key", "Invented", "Related", "Look-alike", "Hedge", "Total"]
    body = [[LANG_NAMES.get(g, "All")] + [counts[g].get(t, 0) for t in types] + [sum(counts[g].values())]
            for g in (*LANGS, "all")]
    return render("lccccccc", head, body,
                  "Held-out questions; each wrong answer accepted by at least one M3 model is counted once.")


def compile_figure(tex):
    subprocess.run([str(MIKTEX / "pdflatex.exe"), "-interaction=nonstopmode", "-halt-on-error", tex.name], cwd=tex.parent,
                   check=True, stdout=subprocess.DEVNULL)
    subprocess.run([str(MIKTEX / "pdftoppm.exe"), "-png", "-r", "300", "-singlefile", tex.with_suffix(".pdf").name, tex.stem],
                   cwd=tex.parent, check=True)
    for ext in (".aux", ".log"):
        tex.with_suffix(ext).unlink(missing_ok=True)


def main():
    figures = {"fig1_markers": fig_markers(), "fig2_difficult": fig_difficult(), "fig3_h1": fig_h1(),
               "fig4_error_types": fig_errors(), "fig5_shared_names": fig_shared(), "fig6_key_test": fig_keytest()}
    for name, text in figures.items():
        write(OUT / "figures" / f"{name}.tex", text)
    tables = {"tab_design": tab_design(), "tab_deviations": tab_deviations(), "tab_natural": tab_natural(), "tab_difficult": tab_difficult(),
              "tab_tests": tab_tests(), "tab_errors": tab_errors()}
    for name, (tex, md) in tables.items():
        write(OUT / "tables" / f"{name}.tex", tex)
        write(OUT / "tables" / f"{name}.md", md)
    if "--compile" in sys.argv:
        for name in figures:
            compile_figure(OUT / "figures" / f"{name}.tex")
            print("compiled", name)
    print("wrote", len(figures), "figures and", len(tables), "tables to", OUT)


if __name__ == "__main__":
    main()
