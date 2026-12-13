-- latex-to-quarto.lua: turn pandoc's LaTeX-reader AST into Quarto Markdown whose
-- numbering matches the course-notes book exactly (Theorem 5.2.1, equation (5.1)).
--
-- Numbers are computed the way LaTeX does (report class, \newtheorem{theorem}[section]
-- with all theorem-like environments sharing one counter) and every labelled item is
-- checked against the book's aux file, so a mismatch stops the build. References
-- (\ref, \eqref, \bookref) become links, across chapters too.
--
-- Metadata (set by build_site.py):
--   labels-file   JSON {"labels": {label: {"num": "5.2.1", "chapter": 5}},  (book aux)
--                       "slugs":  {"5": "05-lqr-lqg", ...}}
--   chapter       this page's chapter number
--   page          "notes" or "problems"
--   alpha-lists   true -> ordered lists become (a), (b), ...
--
-- Theorem titles arrive as a leading SmallCaps inline (inserted by build_site.py).

local ENV_NAME = {
  theorem = "Theorem", lemma = "Lemma", proposition = "Proposition",
  corollary = "Corollary", definition = "Definition", example = "Example",
  remark = "Remark",
}

local LABELS, SLUGS = {}, {}
local CHAPTER, PAGE, ALPHA_LISTS = nil, "notes", false
local sec, subsec, thm, eqn, fig, lst = 0, 0, 0, 0, 0, 0

local function read_json(path)
  local f = assert(io.open(path, "r"), "cannot open " .. path)
  local s = f:read("a"); f:close()
  return pandoc.json.decode(s, false)
end

local function check(label, num)
  local want = LABELS[label]
  if not want then error("label not in book aux: " .. label) end
  if want.num ~= num then
    error(("numbering mismatch for %s: site %s, book %s"):format(label, num, want.num))
  end
end

local function anchor(label) return pandoc.Span({}, pandoc.Attr(label)) end

-- ------------------------------------------------------------------ pass 0: metadata
local pass0 = {
  Meta = function(m)
    local data = read_json(pandoc.utils.stringify(m["labels-file"]))
    LABELS, SLUGS = data.labels, data.slugs
    CHAPTER = tonumber(pandoc.utils.stringify(m["chapter"]))
    PAGE = m["page"] and pandoc.utils.stringify(m["page"]) or "notes"
    ALPHA_LISTS = m["alpha-lists"] and true or false
  end,
}

-- ------------------------------------------------------------------ pass 1: numbering
local function strip_proof_label(blocks)
  local first = blocks[1]
  if not (first and first.t == "Para" and first.content[1] and first.content[1].t == "Emph") then
    return nil
  end
  local name = pandoc.utils.stringify(first.content[1]):gsub("%.$", "")
  first.content:remove(1)
  if first.content[1] and first.content[1].t == "Space" then first.content:remove(1) end
  local last = blocks[#blocks]
  if last and last.t == "Para" then
    local tail = last.content[#last.content]
    if tail and tail.t == "Str" and tail.text:match("◻$") then
      tail.text = tail.text:gsub("[%s\u{a0}]*◻$", "")
      if tail.text == "" then last.content:remove(#last.content) end
    end
  end
  return name
end

local function theorem_block(div, env)
  thm = thm + 1
  local num = ("%d.%d.%d"):format(CHAPTER, sec, thm)
  local title, label
  local para = div.content[1]
  if para and para.t == "Para" then
    local keep = pandoc.Inlines{}
    for _, il in ipairs(para.content) do
      if not title and il.t == "SmallCaps" then title = il.content
      elseif not label and il.t == "Span" and il.attributes.label then label = il.attributes.label
      else keep:insert(il) end
    end
    while keep[1] and (keep[1].t == "Space" or keep[1].t == "SoftBreak") do keep:remove(1) end
    para.content = keep
  end
  if label then check(label, num) end
  local head = pandoc.Inlines{ pandoc.Strong(ENV_NAME[env] .. " " .. num) }
  if title then
    head:insert(pandoc.Space())
    head:insert(pandoc.Str("("))
    head:extend(title)
    head:insert(pandoc.Str(")"))
  end
  head:insert(pandoc.Str("."))
  head:insert(pandoc.Space())
  if para and para.t == "Para" then
    head:extend(para.content); para.content = head
  else
    div.content:insert(1, pandoc.Para(head))
  end
  return pandoc.Div(div.content, pandoc.Attr(label or "", {"thm-block", "thm-" .. env}))
end

-- Split an align body into rows at top-level "\\" (not inside braces or nested
-- environments such as pmatrix/aligned).
local function split_rows(body)
  local rows, depth, start, i = {}, 0, 1, 1
  while i <= #body do
    local c = body:sub(i, i)
    if c == "{" then depth = depth + 1
    elseif c == "}" then depth = depth - 1
    elseif body:sub(i, i + 6) == "\\begin{" then depth = depth + 1
    elseif body:sub(i, i + 4) == "\\end{" then depth = depth - 1
    elseif c == "\\" and body:sub(i + 1, i + 1) == "\\" and depth == 0 then
      table.insert(rows, body:sub(start, i - 1)); start = i + 2; i = i + 1
    end
    i = i + 1
  end
  table.insert(rows, body:sub(start))
  return rows
end

local function number_math(text)
  local env, body = text:match("^%s*\\begin{(%a+)}(.*)\\end{%a+}%s*$")
  if env ~= "equation" and env ~= "align" then return nil end
  if PAGE ~= "notes" then  -- problem sets: keep the math, no numbers
    body = body:gsub("\\label%s*{[^}]*}", "")
    if env == "align" then body = "\\begin{aligned}" .. body .. "\\end{aligned}" end
    return pandoc.Inlines{ pandoc.Math("DisplayMath", body) }
  end
  local anchors, rows = {}, (env == "align") and split_rows(body) or { body }
  for r, row in ipairs(rows) do
    local label = row:match("\\label%s*{([^}]*)}")
    row = row:gsub("\\label%s*{[^}]*}", "")
    if row:match("\\nonumber") or row:match("\\notag") or row:match("^%s*$") then
      row = row:gsub("\\nonumber", ""):gsub("\\notag", "")
    else
      eqn = eqn + 1
      local num = ("%d.%d"):format(CHAPTER, eqn)
      if label then check(label, num); table.insert(anchors, label) end
      row = row .. " \\tag{" .. num .. "}"
    end
    rows[r] = row
  end
  local math
  if env == "align" then
    math = "\\begin{align}" .. table.concat(rows, "\\\\") .. "\\end{align}"
  else
    math = rows[1]:gsub("^%s+", ""):gsub("%s+$", "")
  end
  local out = pandoc.Inlines{}
  for _, l in ipairs(anchors) do out:insert(anchor(l)) end
  out:insert(pandoc.Math("DisplayMath", math))
  return out
end

local pass1 = {
  -- Blocks are visited in document order, so counters advance as LaTeX's would.
  traverse = "topdown",

  Header = function(h)
    local label = h.identifier
    if h.classes:includes("unnumbered") or h.level > 2 or PAGE ~= "notes" then
      if label:match(":") then h.identifier = label end
      return h
    end
    local num
    if h.level == 1 then sec = sec + 1; subsec = 0; thm = 0; num = ("%d.%d"):format(CHAPTER, sec)
    else subsec = subsec + 1; num = ("%d.%d.%d"):format(CHAPTER, sec, subsec) end
    if label:match(":") then check(label, num) end
    h.content:insert(1, pandoc.Space())
    h.content:insert(1, pandoc.Span(pandoc.Str(num), pandoc.Attr("", {"header-section-number"})))
    return h
  end,

  Div = function(div)
    local cls = div.classes[1]
    if cls and ENV_NAME[cls] then
      local out = theorem_block(div, cls)
      -- keep walking inside the block (equations inside theorems are numbered too)
      return out:walk({ Math = function(m)
        if m.mathtype == "DisplayMath" then return number_math(m.text) end end }), false
    end
    if cls == "proof" then
      local name = strip_proof_label(div.content)
      local attrs = {}
      if name and name ~= "Proof" then attrs.name = name end
      return pandoc.Div(div.content, pandoc.Attr("", {"proof"}, attrs))
    end
    if cls == "chapterabstract" then
      return pandoc.Div(div.content,
        pandoc.Attr("", {"callout-note"}, {{"title", "In this chapter"}, {"appearance", "simple"}}))
    end
  end,

  Math = function(m)
    if m.mathtype == "DisplayMath" then return number_math(m.text) end
  end,

  -- Figures and listings are numbered per chapter (C.n), like the report class.
  Figure = function(f)
    fig = fig + 1
    local num = ("%d.%d"):format(CHAPTER, fig)
    local label = f.identifier
    if label ~= "" then check(label, num) end
    local cap = f.caption.long[1]
    if cap then cap.content:insert(1, pandoc.Space()); cap.content:insert(1, pandoc.Strong("Figure " .. num .. ":")) end
    f.identifier = ""
    -- false: do not descend into the result, or this Figure would be visited again
    return pandoc.Div({f}, pandoc.Attr(label, {"course-figure"})), false
  end,

  CodeBlock = function(cb)
    local caption = cb.attributes.caption
    if not caption then return nil end
    lst = lst + 1
    local num = ("%d.%d"):format(CHAPTER, lst)
    local label = cb.attributes.label or cb.identifier
    if label ~= "" then check(label, num) end
    local code = pandoc.CodeBlock(cb.text, pandoc.Attr("", {"python"}))
    local cap = pandoc.Para({ pandoc.Strong("Listing " .. num .. ":"), pandoc.Space(), pandoc.Str(caption) })
    return pandoc.Div({cap, code}, pandoc.Attr(label, {"course-listing"})), false
  end,

  OrderedList = function(ol)
    if ALPHA_LISTS then
      ol.listAttributes = pandoc.ListAttributes(1, "LowerAlpha", "TwoParens")
      return ol
    end
  end,
}

-- ------------------------------------------------------------------ pass 2: references
local function href(label)
  local info = LABELS[label]
  if not info then error("reference to unknown label: " .. label) end
  if info.chapter == CHAPTER and PAGE == "notes" then return "#" .. label end
  if info.chapter == CHAPTER then return "notes.qmd#" .. label end
  return "../" .. SLUGS[("%d"):format(info.chapter)] .. "/notes.qmd#" .. label
end

-- \cref names the target from its label prefix (cleveref, capitalize + noabbrev).
local CREF_NAME = {
  thm = "Theorem", lem = "Lemma", prop = "Proposition", cor = "Corollary",
  def = "Definition", ex = "Example", rem = "Remark", eq = "Equation",
  sec = "Section", fig = "Figure", lst = "Listing", tab = "Table",
}

local function cref(refs)
  local out, i = pandoc.Inlines{}, 0
  local list = {}
  for r in refs:gmatch("[^,%s]+") do table.insert(list, r) end
  for _, r in ipairs(list) do
    i = i + 1
    local num = LABELS[r] and LABELS[r].num or error("reference to unknown label: " .. r)
    local name = CREF_NAME[r:match("^(%a+):")] or error("no cref name for label " .. r)
    if i > 1 then
      out:insert(pandoc.Str(i == #list and " and " or ", "))
    end
    local text = name .. "\u{a0}" .. ((name == "Equation") and ("(" .. num .. ")") or num)
    out:insert(pandoc.Link(text, href(r)))
  end
  return out
end

local pass2 = {
  Link = function(link)
    local rtype, ref = link.attributes["reference-type"], link.attributes["reference"]
    if not rtype or not ref then return nil end
    if rtype:match("^ref%+") then return cref(ref) end   -- \\cref / \\Cref
    local num = LABELS[ref] and LABELS[ref].num or error("reference to unknown label: " .. ref)
    local text = (rtype == "eqref") and ("(" .. num .. ")") or num
    return pandoc.Link(text, href(ref))
  end,
}

return { pass0, pass1, pass2 }
