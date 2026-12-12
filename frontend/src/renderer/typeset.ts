// Tables and maths in TeX, typeset (doc/ACP.md 10.7, M12 and M13).  The
// engine sends each as an inline object in the place of its text, to a
// frontend that claims the capability `typeset` (ENGINE 4.3).  A table is
// an HTML table whose columns size themselves; maths is MathML, which
// KaTeX makes from the TeX and Chromium draws with the system's maths font.

import katex from "katex";

/** A piece of a cell: text in a face, perhaps with a command that a click runs, or maths. */
export type CellPiece = [string, number] | [string, number, { command: string[]; title?: string }] | { math: string };

export interface Table {
  align: (string | null)[];
  rows: CellPiece[][][]; // the first row is the header
}

export interface Runner {
  command(name: string, args: string[]): void;
}

/** TEX as MathML, in a block of its own if BLOCK.  TeX that KaTeX cannot read is shown as it was written, in the face `error`. */
export function mathElement(tex: string, block: boolean): HTMLSpanElement {
  const span = document.createElement("span");
  span.className = block ? "rig-math rig-math-block" : "rig-math";
  // `trust` is off, so that no TeX makes a link or loads anything.
  katex.render(tex, span, { output: "mathml", displayMode: block, throwOnError: false, trust: false, errorColor: "var(--rig-error)" });
  span.title = tex;
  return span;
}

/** The alignment of column INDEX, as CSS: Markdown's `:--`, `:-:` and `--:`. */
export function alignOf(table: Table, index: number): string {
  const align = table.align[index];
  return align === "center" || align === "right" || align === "left" ? align : "";
}

function cellElement(tag: "th" | "td", pieces: CellPiece[], align: string, host: Runner | null): HTMLTableCellElement {
  const cell = document.createElement(tag);
  if (align) cell.style.textAlign = align;
  for (const piece of pieces) {
    if (!Array.isArray(piece)) {
      cell.append(mathElement(piece.math, false));
      continue;
    }
    const span = document.createElement("span");
    if (piece[1] !== 0) span.className = `f${piece[1]}`;
    span.textContent = piece[0]; // text, never markup
    const does = piece[2];
    if (does && Array.isArray(does.command) && does.command.length > 0) {
      // A link: a click opens it, as it does in a line of the text (doc/ACP.md M5).
      if (does.title) span.title = does.title;
      span.setAttribute("role", "link");
      span.addEventListener("mousedown", (event) => {
        event.stopPropagation();
        event.preventDefault();
      });
      span.addEventListener("click", (event) => {
        event.stopPropagation();
        host?.command(does.command[0] as string, does.command.slice(1));
      });
    }
    cell.append(span);
  }
  return cell;
}

/** TABLE as an HTML table: its first row is the header. */
export function tableElement(table: Table, host: Runner | null): HTMLTableElement {
  const element = document.createElement("table");
  element.className = "rig-table";
  const columns = Math.max(0, ...table.rows.map((row) => row.length));
  table.rows.forEach((row, index) => {
    const part = index === 0 ? element.createTHead() : (element.tBodies[0] ?? element.createTBody());
    const tr = part.insertRow();
    for (let column = 0; column < columns; column++) {
      tr.append(cellElement(index === 0 ? "th" : "td", row[column] ?? [], alignOf(table, column), host));
    }
  });
  return element;
}
