import { Unzip, UnzipInflate } from "fflate";
import * as txml from "txml/txml";
import { definePDFJSModule, extractText, getDocumentProxy } from "unpdf";
import * as pdfjs from "unpdf/pdfjs";

definePDFJSModule(() => Promise.resolve(pdfjs));

const MAX_ZIP_ENTRIES = 500;
const MAX_TOTAL_UNCOMPRESSED = 25 * 1024 * 1024;
const MAX_ENTRY_UNCOMPRESSED = 12 * 1024 * 1024;
const MAX_CSV_ROWS_PER_SHEET = 2000;
const MAX_SECTION_CHARS = 4500;
const MAX_XLSX_SHEETS = 64;
const MAX_EXTRACTED_CHARS = 2 * 1024 * 1024;
const MAX_XML_DEPTH = 128;

const utf8Decoder = new TextDecoder("utf-8", { fatal: false });

function decodeEntities(str) {
  if (!str || !str.includes("&")) return str || "";
  return str.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos);/g, (_m, ent) => {
    if (ent === "amp") return "&";
    if (ent === "lt") return "<";
    if (ent === "gt") return ">";
    if (ent === "quot") return '"';
    if (ent === "apos") return "'";
    if (ent.startsWith("#x") || ent.startsWith("#X")) {
      const cp = parseInt(ent.slice(2), 16);
      return Number.isFinite(cp) && cp >= 0 && cp <= 0x10ffff ? String.fromCodePoint(cp) : "";
    }
    if (ent.startsWith("#")) {
      const cp = parseInt(ent.slice(1), 10);
      return Number.isFinite(cp) && cp >= 0 && cp <= 0x10ffff ? String.fromCodePoint(cp) : "";
    }
    return "";
  });
}

function isRelevantOfficeXml(name) {
  const lower = name.toLowerCase();
  if (lower.endsWith(".xml") || lower.endsWith(".rels")) {
    // Skip embedded media/charts/drawings/theme bloat
    if (
      lower.startsWith("word/media/") ||
      lower.startsWith("ppt/media/") ||
      lower.startsWith("xl/media/") ||
      lower.startsWith("pictures/") ||
      lower.startsWith("thumbnails/")
    ) {
      return false;
    }
    return true;
  }
  return false;
}

function unzipOfficeXml(bytes) {
  const files = {};
  let entriesSeen = 0;
  let actualTotal = 0;
  let fatalErr = null;

  const unzipper = new Unzip((file) => {
    if (fatalErr) return;
    entriesSeen += 1;
    if (entriesSeen > MAX_ZIP_ENTRIES) {
      fatalErr = new Error("Archive exceeds maximum entry limit (" + MAX_ZIP_ENTRIES + ").");
      return;
    }
    if (!isRelevantOfficeXml(file.name)) return;
    const chunks = [];
    let entryBytes = 0;
    file.ondata = (err, data, final) => {
      if (fatalErr) return;
      if (err) {
        fatalErr = err;
        return;
      }
      if (data && data.byteLength > 0) {
        entryBytes += data.byteLength;
        if (entryBytes > MAX_ENTRY_UNCOMPRESSED) {
          fatalErr = new Error("Archive XML entry exceeds size limit: " + file.name);
          return;
        }
        actualTotal += data.byteLength;
        if (actualTotal > MAX_TOTAL_UNCOMPRESSED) {
          fatalErr = new Error("Archive decompressed XML size exceeds 25 MB safety limit.");
          return;
        }
        chunks.push(data);
      }
      if (final) {
        const merged = new Uint8Array(entryBytes);
        let off = 0;
        for (const c of chunks) {
          merged.set(c, off);
          off += c.byteLength;
        }
        files[file.name] = merged;
      }
    };
    file.start();
  });
  unzipper.register(UnzipInflate);
  unzipper.push(bytes, true);
  if (fatalErr) throw fatalErr;
  return files;
}

function readXmlText(files, path) {
  const buf = files[path];
  if (!buf) return "";
  return utf8Decoder.decode(buf);
}

function parseXml(xmlStr) {
  if (!xmlStr) return [];
  return txml.parse(xmlStr, { keepComments: false, keepWhitespace: true });
}

function localName(tag) {
  if (!tag) return "";
  const idx = tag.indexOf(":");
  return idx >= 0 ? tag.slice(idx + 1) : tag;
}

function collectText(nodes, targetTagNames) {
  const out = [];
  function walk(node, depth) {
    if (depth > MAX_XML_DEPTH) return;
    if (typeof node === "string") {
      if (!targetTagNames) out.push(decodeEntities(node));
      return;
    }
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) {
      for (const item of node) walk(item, depth + 1);
      return;
    }
    const ln = localName(node.tagName);
    if (ln === "tab") {
      out.push("\t");
      return;
    }
    if (ln === "br" || ln === "cr" || ln === "line-break") {
      out.push("\n");
      return;
    }
    if (targetTagNames && targetTagNames.has(ln)) {
      if (Array.isArray(node.children)) {
        for (const ch of node.children) {
          if (typeof ch === "string") out.push(decodeEntities(ch));
          else walk(ch, depth + 1);
        }
      }
      return;
    }
    if (Array.isArray(node.children)) {
      for (const ch of node.children) walk(ch, depth + 1);
    }
  }
  walk(nodes, 0);
  return out.join("");
}

function findNodes(nodes, predicate) {
  const found = [];
  function walk(node, depth) {
    if (depth > MAX_XML_DEPTH) return;
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) {
      for (const item of node) walk(item, depth + 1);
      return;
    }
    if (predicate(node)) {
      found.push(node);
    }
    if (Array.isArray(node.children)) {
      for (const ch of node.children) walk(ch, depth + 1);
    }
  }
  walk(nodes, 0);
  return found;
}

function csvEscape(val) {
  const s = String(val ?? "");
  if (/[",\r\n]/.test(s)) {
    return '"' + s.replace(/"/g, '""') + '"';
  }
  return s;
}

function splitLongTextIntoSections(titlePrefix, text) {
  const trimmed = (text || "").trim();
  if (!trimmed) return [];
  if (trimmed.length <= MAX_SECTION_CHARS) {
    return [{ name: titlePrefix + " 1", text: trimmed }];
  }
  const paragraphs = trimmed.split(/\n{2,}/);
  const sections = [];
  let buf = [];
  let bufLen = 0;
  let idx = 1;
  for (const para of paragraphs) {
    if (bufLen + para.length + 2 > MAX_SECTION_CHARS && buf.length > 0) {
      sections.push({ name: titlePrefix + " " + idx++, text: buf.join("\n\n") });
      buf = [];
      bufLen = 0;
    }
    if (para.length > MAX_SECTION_CHARS) {
      for (let off = 0; off < para.length; off += MAX_SECTION_CHARS) {
        sections.push({
          name: titlePrefix + " " + idx++,
          text: para.slice(off, off + MAX_SECTION_CHARS),
        });
      }
    } else {
      buf.push(para);
      bufLen += para.length + 2;
    }
  }
  if (buf.length > 0) {
    sections.push({ name: titlePrefix + " " + idx, text: buf.join("\n\n") });
  }
  return sections;
}

function parseDocx(files) {
  const xml = readXmlText(files, "word/document.xml");
  if (!xml) throw new Error("Missing word/document.xml in DOCX archive.");
  const tree = parseXml(xml);
  const bodyNodes = findNodes(tree, (n) => localName(n.tagName) === "body");
  const rootChildren =
    bodyNodes.length > 0 && Array.isArray(bodyNodes[0].children)
      ? bodyNodes[0].children
      : tree;

  const blocks = [];
  const tTags = new Set(["t", "delText"]);

  for (const child of rootChildren) {
    if (!child || typeof child !== "object") continue;
    const ln = localName(child.tagName);
    if (ln === "p") {
      const styleNodes = findNodes(child, (n) => localName(n.tagName) === "pStyle");
      const styleVal =
        styleNodes[0] && styleNodes[0].attributes
          ? styleNodes[0].attributes["w:val"] || styleNodes[0].attributes.val || ""
          : "";
      const text = collectText(child, tTags).trim();
      if (!text) continue;
      const hm = /^Heading([1-6])$/i.exec(styleVal);
      if (hm) {
        blocks.push("#".repeat(Number(hm[1])) + " " + text);
      } else {
        blocks.push(text);
      }
    } else if (ln === "tbl") {
      const rows = findNodes(child, (n) => localName(n.tagName) === "tr");
      const mdRows = [];
      for (const r of rows) {
        const cells = (r.children || []).filter(
          (c) => c && typeof c === "object" && localName(c.tagName) === "tc"
        );
        const vals = cells.map((c) =>
          collectText(c, tTags).replace(/\s+/g, " ").replace(/\|/g, "\\|").trim()
        );
        if (vals.some(Boolean)) {
          mdRows.push("| " + vals.join(" | ") + " |");
        }
      }
      if (mdRows.length > 0) {
        const colCount = mdRows[0].split("|").length - 2;
        if (mdRows.length > 1 && colCount > 0) {
          mdRows.splice(1, 0, "| " + Array(colCount).fill("---").join(" | ") + " |");
        }
        blocks.push(mdRows.join("\n"));
      }
    }
  }

  const fullText = blocks.join("\n\n");
  const sections = splitLongTextIntoSections("Section", fullText);
  return {
    kind: "docx",
    summary: sections.length + " section(s), " + fullText.length + " chars",
    sections,
    unitLabel: "section",
    sheetNames: [],
    scanned: false,
    extractedText: fullText,
  };
}

function parsePptx(files) {
  const slideEntries = Object.keys(files)
    .map((k) => {
      const m = /^ppt\/slides\/slide(\d+)\.xml$/i.exec(k);
      return m ? { key: k, num: Number(m[1]) } : null;
    })
    .filter(Boolean)
    .sort((a, b) => a.num - b.num);

  if (slideEntries.length === 0) {
    throw new Error("No slides found in PPTX archive.");
  }

  const sections = [];
  const tTags = new Set(["t"]);
  for (const s of slideEntries) {
    const tree = parseXml(readXmlText(files, s.key));
    const paras = findNodes(tree, (n) => localName(n.tagName) === "p");
    const lines = paras
      .map((p) => collectText(p, tTags).trim())
      .filter(Boolean);

    const noteKey = "ppt/notesSlides/notesSlide" + s.num + ".xml";
    const noteXml = readXmlText(files, noteKey);
    if (noteXml) {
      const noteParas = findNodes(parseXml(noteXml), (n) => localName(n.tagName) === "p");
      const noteText = noteParas
        .map((p) => collectText(p, tTags).trim())
        .filter((line) => line && line !== String(s.num))
        .join("\n");
      if (noteText) {
        lines.push("\n[Speaker Notes]\n" + noteText);
      }
    }

    sections.push({
      name: "Slide " + s.num,
      text: lines.join("\n") || "(empty slide)",
    });
  }

  const fullText = sections.map((s) => "## " + s.name + "\n" + s.text).join("\n\n");
  return {
    kind: "pptx",
    summary: sections.length + " slide(s), " + fullText.length + " chars",
    sections,
    unitLabel: "slide",
    sheetNames: [],
    scanned: false,
    extractedText: fullText,
  };
}

function colLettersToIndex(ref) {
  const m = /^([A-Z]+)/i.exec(ref || "");
  if (!m) return -1;
  let idx = 0;
  const letters = m[1].toUpperCase();
  for (let i = 0; i < letters.length; i++) {
    idx = idx * 26 + (letters.charCodeAt(i) - 64);
  }
  return idx - 1;
}

function parseXlsx(files) {
  const sharedStrings = [];
  const ssXml = readXmlText(files, "xl/sharedStrings.xml");
  if (ssXml) {
    const siNodes = findNodes(parseXml(ssXml), (n) => localName(n.tagName) === "si");
    const tTags = new Set(["t"]);
    for (const si of siNodes) {
      sharedStrings.push(collectText(si, tTags));
    }
  }

  // Map rId -> target worksheet path
  const relMap = {};
  const relsXml = readXmlText(files, "xl/_rels/workbook.xml.rels");
  if (relsXml) {
    for (const rel of findNodes(parseXml(relsXml), (n) => localName(n.tagName) === "Relationship")) {
      const attrs = rel.attributes || {};
      if (attrs.Id && attrs.Target) {
        let target = attrs.Target.replace(/^\/+/, "");
        if (!target.startsWith("xl/")) target = "xl/" + target;
        relMap[attrs.Id] = target;
      }
    }
  }

  const sheetSpecs = [];
  const wbXml = readXmlText(files, "xl/workbook.xml");
  if (wbXml) {
    for (const sh of findNodes(parseXml(wbXml), (n) => localName(n.tagName) === "sheet")) {
      const attrs = sh.attributes || {};
      const name = decodeEntities(attrs.name || "Sheet");
      const rid = attrs["r:id"] || attrs.id || "";
      const path = relMap[rid];
      if (path && files[path]) {
        sheetSpecs.push({ name, path });
      }
    }
  }

  if (sheetSpecs.length === 0) {
    const fallback = Object.keys(files)
      .filter((k) => /^xl\/worksheets\/sheet\d+\.xml$/i.test(k))
      .sort();
    for (let i = 0; i < fallback.length; i++) {
      sheetSpecs.push({ name: "Sheet" + (i + 1), path: fallback[i] });
    }
  }

  if (sheetSpecs.length === 0) {
    throw new Error("No worksheets found in XLSX archive.");
  }

  const sections = [];
  const sheetNames = [];
  const tTags = new Set(["t"]);
  let totalChars = 0;

  for (const spec of sheetSpecs.slice(0, MAX_XLSX_SHEETS)) {
    if (totalChars >= MAX_EXTRACTED_CHARS) break;
    sheetNames.push(spec.name);
    const tree = parseXml(readXmlText(files, spec.path));
    const rowNodes = findNodes(tree, (n) => localName(n.tagName) === "row");
    const csvLines = [];
    let truncatedRows = false;

    for (const row of rowNodes) {
      if (csvLines.length >= MAX_CSV_ROWS_PER_SHEET || totalChars >= MAX_EXTRACTED_CHARS) {
        truncatedRows = true;
        break;
      }
      const cells = (row.children || []).filter(
        (c) => c && typeof c === "object" && localName(c.tagName) === "c"
      );
      const rowVals = [];
      let nextCol = 0;
      for (const cell of cells) {
        const attrs = cell.attributes || {};
        const colIdx = colLettersToIndex(attrs.r);
        const pos = colIdx >= 0 ? colIdx : nextCol;
        if (pos > 256) continue;
        while (rowVals.length < pos) rowVals.push("");
        const cType = attrs.t || "";
        let val = "";
        if (cType === "inlineStr") {
          val = collectText(cell, tTags);
        } else {
          const vNode = (cell.children || []).find(
            (n) => n && typeof n === "object" && localName(n.tagName) === "v"
          );
          const rawV = vNode ? collectText(vNode, null).trim() : "";
          if (cType === "s") {
            const idx = parseInt(rawV, 10);
            val = Number.isFinite(idx) && sharedStrings[idx] !== undefined ? sharedStrings[idx] : "";
          } else if (cType === "b") {
            val = rawV === "1" ? "TRUE" : "FALSE";
          } else {
            val = rawV;
          }
        }
        rowVals[pos] = val;
        nextCol = pos + 1;
      }
      if (rowVals.some((v) => v !== "")) {
        const line = rowVals.map(csvEscape).join(",");
        csvLines.push(line);
        totalChars += line.length + 1;
      }
    }

    if (truncatedRows) {
      csvLines.push("# ... truncated after " + MAX_CSV_ROWS_PER_SHEET + " rows (use run_python with pandas/calamine for full sheet)");
    }
    sections.push({
      name: spec.name,
      text: csvLines.join("\n") || "(empty sheet)",
    });
  }

  let fullText = sections.map((s) => "## Sheet: " + s.name + "\n" + s.text).join("\n\n");
  if (fullText.length > MAX_EXTRACTED_CHARS) {
    fullText = fullText.slice(0, MAX_EXTRACTED_CHARS);
  }
  return {
    kind: "xlsx",
    summary: sheetNames.length + " sheet(s): " + sheetNames.join(", "),
    sections,
    unitLabel: "sheet",
    sheetNames,
    scanned: false,
    extractedText: fullText,
  };
}

function parseOpenDocument(files, ext) {
  const xml = readXmlText(files, "content.xml");
  if (!xml) throw new Error("Missing content.xml in OpenDocument archive.");
  const tree = parseXml(xml);

  if (ext === "ods") {
    const tables = findNodes(tree, (n) => localName(n.tagName) === "table");
    const sections = [];
    const sheetNames = [];
    for (let ti = 0; ti < tables.length; ti++) {
      const tbl = tables[ti];
      const name = decodeEntities(
        (tbl.attributes && (tbl.attributes["table:name"] || tbl.attributes.name)) ||
          "Sheet" + (ti + 1)
      );
      sheetNames.push(name);
      const rows = (tbl.children || []).filter(
        (n) => n && typeof n === "object" && localName(n.tagName) === "table-row"
      );
      const csvLines = [];
      for (const r of rows) {
        if (csvLines.length >= MAX_CSV_ROWS_PER_SHEET) break;
        const rowVals = [];
        for (const cell of r.children || []) {
          if (!cell || typeof cell !== "object") continue;
          const cln = localName(cell.tagName);
          if (cln !== "table-cell" && cln !== "covered-table-cell") continue;
          const rep = Math.min(
            64,
            Math.max(
              1,
              parseInt(
                (cell.attributes && cell.attributes["table:number-columns-repeated"]) || "1",
                10
              ) || 1
            )
          );
          const text = collectText(cell, null).replace(/\s+/g, " ").trim();
          if (!text && rep > 16) continue;
          for (let k = 0; k < rep && rowVals.length < 256; k++) {
            rowVals.push(text);
          }
        }
        while (rowVals.length > 0 && rowVals[rowVals.length - 1] === "") {
          rowVals.pop();
        }
        if (rowVals.length > 0) {
          csvLines.push(rowVals.map(csvEscape).join(","));
        }
      }
      sections.push({ name, text: csvLines.join("\n") || "(empty sheet)" });
    }
    const fullText = sections.map((s) => "## Sheet: " + s.name + "\n" + s.text).join("\n\n");
    return {
      kind: "ods",
      summary: sheetNames.length + " sheet(s): " + sheetNames.join(", "),
      sections,
      unitLabel: "sheet",
      sheetNames,
      scanned: false,
      extractedText: fullText,
    };
  }

  if (ext === "odp") {
    const pages = findNodes(tree, (n) => localName(n.tagName) === "page");
    const sections = pages.map((pg, idx) => {
      const paras = findNodes(pg, (n) => {
        const ln = localName(n.tagName);
        return ln === "p" || ln === "h";
      });
      const text = paras
        .map((p) => collectText(p, null).trim())
        .filter(Boolean)
        .join("\n");
      return {
        name: "Slide " + (idx + 1),
        text: text || "(empty slide)",
      };
    });
    const fullText = sections.map((s) => "## " + s.name + "\n" + s.text).join("\n\n");
    return {
      kind: "odp",
      summary: sections.length + " slide(s), " + fullText.length + " chars",
      sections,
      unitLabel: "slide",
      sheetNames: [],
      scanned: false,
      extractedText: fullText,
    };
  }

  // ODT
  const blocks = [];
  const textBodies = findNodes(tree, (n) => localName(n.tagName) === "text");
  const rootChildren =
    textBodies.length > 0 && Array.isArray(textBodies[0].children)
      ? textBodies[0].children
      : tree;

  for (const child of rootChildren) {
    if (!child || typeof child !== "object") continue;
    const ln = localName(child.tagName);
    if (ln === "h") {
      const lvl = Math.min(
        6,
        Math.max(
          1,
          parseInt(
            (child.attributes && child.attributes["text:outline-level"]) || "1",
            10
          ) || 1
        )
      );
      const t = collectText(child, null).trim();
      if (t) blocks.push("#".repeat(lvl) + " " + t);
    } else if (ln === "p") {
      const t = collectText(child, null).trim();
      if (t) blocks.push(t);
    } else if (ln === "list") {
      const items = findNodes(child, (n) => localName(n.tagName) === "list-item");
      for (const it of items) {
        const t = collectText(it, null).trim();
        if (t) blocks.push("- " + t);
      }
    } else if (ln === "table") {
      const rows = findNodes(child, (n) => localName(n.tagName) === "table-row");
      const mdRows = [];
      for (const r of rows) {
        const cells = (r.children || []).filter(
          (c) => c && typeof c === "object" && localName(c.tagName) === "table-cell"
        );
        const vals = cells.map((c) =>
          collectText(c, null).replace(/\s+/g, " ").replace(/\|/g, "\\|").trim()
        );
        if (vals.some(Boolean)) mdRows.push("| " + vals.join(" | ") + " |");
      }
      if (mdRows.length > 0) blocks.push(mdRows.join("\n"));
    }
  }

  const fullText = blocks.join("\n\n");
  const sections = splitLongTextIntoSections("Section", fullText);
  return {
    kind: "odt",
    summary: sections.length + " section(s), " + fullText.length + " chars",
    sections,
    unitLabel: "section",
    sheetNames: [],
    scanned: false,
    extractedText: fullText,
  };
}

async function parsePdf(bytes) {
  const pdf = await getDocumentProxy(bytes, { useSystemFonts: true });
  try {
    const { totalPages, text } = await extractText(pdf, { mergePages: false });
    const pageTexts = Array.isArray(text) ? text : [String(text || "")];
    const sections = pageTexts.map((pg, idx) => ({
      name: "Page " + (idx + 1),
      text: (pg || "").trim(),
    }));
    const totalChars = sections.reduce((sum, s) => sum + s.text.length, 0);
    const scanned = totalPages > 0 && totalChars < 8;
    const fullText = sections
      .map((s) => "## " + s.name + "\n" + (s.text || "(no text layer on page)"))
      .join("\n\n");
    return {
      kind: "pdf",
      summary: scanned
        ? totalPages + " page(s) (scanned/image-only PDF — no text layer)"
        : totalPages + " page(s), " + totalChars + " chars",
      sections,
      unitLabel: "page",
      sheetNames: [],
      scanned,
      extractedText: fullText,
    };
  } finally {
    try {
      await pdf.destroy();
    } catch (_) {}
  }
}

export async function parseDocument(uint8Array, filename) {
  const bytes = uint8Array instanceof Uint8Array ? uint8Array : new Uint8Array(uint8Array);
  const ext = (filename || "").split(".").pop().toLowerCase();

  if (ext === "pdf") {
    return await parsePdf(bytes);
  }
  if (ext === "docx" || ext === "pptx" || ext === "xlsx" || ext === "odt" || ext === "ods" || ext === "odp") {
    const files = unzipOfficeXml(bytes);
    if (ext === "docx") return parseDocx(files);
    if (ext === "pptx") return parsePptx(files);
    if (ext === "xlsx") return parseXlsx(files);
    return parseOpenDocument(files, ext);
  }
  throw new Error("Unsupported binary document extension: ." + ext);
}
