-- latex-to-quarto.lua: turn pandoc's LaTeX-reader AST into Quarto-flavoured Markdown.
--
--  * theorem-like Divs  -> Quarto cross-ref blocks  (::: {#thm-...} / ## Title)
--  * proof Divs         -> ::: {.proof}  (pandoc's "Proof." label and QED box removed)
--  * chapterabstract    -> callout
--  * equation / align   -> $$ ... $$ {#eq-...}
--  * \ref / \eqref / \cref -> Quarto @-references
--  * section ids        sec:x -> sec-x
-- Theorem titles arrive as a leading SmallCaps inline (inserted by tex2qmd.py).

local ENV_PREFIX = {
  theorem = "thm", lemma = "lem", proposition = "prp", corollary = "cor",
  definition = "def", example = "exm", remark = "rem",
}
-- LaTeX label prefix -> Quarto cross-ref prefix
local LABEL_PREFIX = {
  thm = "thm", lem = "lem", prop = "prp", prp = "prp", cor = "cor", def = "def",
  ex = "exm", exm = "exm", example = "exm", rem = "rem", sec = "sec", eq = "eq",
}

local label_map = {}   -- latex label -> quarto id
local auto_n = 0

local function to_id(label, prefix_override)
  if label_map[label] then return label_map[label] end
  local pre, rest = label:match("^([%a]+):(.*)$")
  local qpre = prefix_override or (pre and LABEL_PREFIX[pre]) or "sec"
  local id = qpre .. "-" .. (rest or label):gsub("[:_]", "-")
  label_map[label] = id
  return id
end

local ALPHA_LISTS = false

-- ---------------------------------------------------------------- pass 1
local function strip_proof_markers(blocks)
  local first = blocks[1]
  if first and first.t == "Para" and first.content[1] and first.content[1].t == "Emph" then
    local label = pandoc.utils.stringify(first.content[1])
    local name = label:gsub("%.$", "")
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
  return nil
end

local function theorem_div(div, env)
  local title, label
  local para = div.content[1]
  if para and para.t == "Para" then
    local keep = pandoc.Inlines{}
    for _, il in ipairs(para.content) do
      if not title and il.t == "SmallCaps" then
        title = il.content
      elseif not label and il.t == "Span" and il.attributes.label then
        label = il.attributes.label
      else
        keep:insert(il)
      end
    end
    -- drop leading whitespace left behind
    while keep[1] and (keep[1].t == "Space" or keep[1].t == "SoftBreak") do keep:remove(1) end
    para.content = keep
  end
  local id
  if label then id = to_id(label, ENV_PREFIX[env])
  else auto_n = auto_n + 1; id = ENV_PREFIX[env] .. "-auto-" .. auto_n end
  local blocks = pandoc.Blocks{}
  if title then blocks:insert(pandoc.Header(2, title)) end
  blocks:extend(div.content)
  return pandoc.Div(blocks, pandoc.Attr(id))
end

local function clean_math(text)
  local labels = {}
  text = text:gsub("\\label%s*{([^}]*)}", function(l) table.insert(labels, l); return "" end)
  text = text:gsub("\\nonumber", ""):gsub("\\notag", "")
  local env = text:match("\\begin{(%a+%*?)}")
  if env == "equation" or env == "equation*" then
    text = text:gsub("\\begin{equation%*?}", ""):gsub("\\end{equation%*?}", "")
  elseif env == "align" or env == "align*" then
    text = text:gsub("\\begin{align%*?}", "\\begin{aligned}"):gsub("\\end{align%*?}", "\\end{aligned}")
  end
  text = text:gsub("^%s+", ""):gsub("%s+$", "")
  return text, labels
end

-- Meta must be read before lists are visited (typewise traversal visits Meta last).
local pass0 = { Meta = function(m) ALPHA_LISTS = m["alpha-lists"] and true or false end }

local pass1 = {

  Header = function(h)
    if h.identifier:match(":") then h.identifier = to_id(h.identifier, "sec") end
    return h
  end,

  Math = function(m)
    if m.mathtype ~= "DisplayMath" then return nil end
    local text, labels = clean_math(m.text)
    if #labels == 0 then return pandoc.Math("DisplayMath", text) end
    local id = to_id(labels[1], "eq")
    for i = 2, #labels do label_map[labels[i]] = id end  -- multi-label align: share one number
    return pandoc.RawInline("markdown", "$$\n" .. text .. "\n$$ {#" .. id .. "}")
  end,

  Div = function(div)
    local cls = div.classes[1]
    if cls and ENV_PREFIX[cls] then return theorem_div(div, cls) end
    if cls == "proof" then
      local name = strip_proof_markers(div.content)
      local attrs = {}
      if name and name ~= "Proof" then attrs.name = name end
      return pandoc.Div(div.content, pandoc.Attr("", {"proof"}, attrs))
    end
    if cls == "chapterabstract" then
      return pandoc.Div(div.content,
        pandoc.Attr("", {"callout-note"}, {title = "In this chapter", appearance = "simple"}))
    end
  end,

  OrderedList = function(ol)
    if ALPHA_LISTS then
      ol.listAttributes = pandoc.ListAttributes(1, "LowerAlpha", "TwoParens")
      return ol
    end
  end,
}

-- ---------------------------------------------------------------- pass 2
local pass2 = {
  Link = function(link)
    local rtype = link.attributes["reference-type"]
    local ref = link.attributes["reference"]
    if not rtype or not ref then return nil end
    local id = to_id(ref)
    if rtype == "eqref" or rtype == "cref" or rtype == "Cref" or rtype == "autoref" then
      return pandoc.RawInline("markdown", "@" .. id)
    end
    -- plain \ref: number only (the source already says "Definition~\ref{...}")
    return pandoc.RawInline("markdown", "[-@" .. id .. "]")
  end,
}

return { pass0, pass1, pass2 }
