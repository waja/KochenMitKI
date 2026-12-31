-- Pandoc filter for the release PDFs. It sees every image that Pandoc finds, so unlike
-- check_recipes.py it does not depend on how the image is written.
-- luacheck: read globals pandoc

-- Fail for images from the disk, but allow images from the web.
local function check_image(image)
  local source = image.src:lower()
  if not source:match("^https?://") and not source:match("^data:") then
    error("local images are not supported: " .. image.src)
  end
  -- Pandoc writes other attributes, such as "page" and "trim", into the LaTeX code as is.
  local attributes = image.attributes
  image.attributes = { width = attributes.width, height = attributes.height }
  return image
end

-- Newer versions of Pandoc do the same with "latex-placement".
local function clean_figure(figure)
  figure.attributes = {}
  return figure
end

-- Add an empty span with an identifier to the start of a div.
local function add_target(div, id)
  local target = pandoc.Span({}, pandoc.Attr(id))
  local first = div.content[1]
  if first and (first.t == "Para" or first.t == "Plain") then
    first.content:insert(1, target)
    div.content[1] = first
  else
    div.content:insert(1, pandoc.Plain({ target }))
  end
end

-- LaTeX in Markdown is disabled, so this is the way to start a new page.
local function start_page(div)
  local newpage = div.classes:includes("newpage")
  local id = div.identifier
  -- Pandoc writes bibliographies as LaTeX code, including the attribute "entry-spacing".
  local bibliography = id == "refs"
    or div.classes:includes("csl-bib-body")
    or div.classes:includes("csl-entry")
  if bibliography then
    id = ""
  elseif id:match("^ref%-") then
    -- Pandoc writes every div with such an identifier as an entry of a bibliography, but
    -- it can be the target of a link. A span keeps the target.
    add_target(div, id)
    id = ""
  end
  div.attr = pandoc.Attr(id)
  if newpage then
    return { pandoc.RawBlock("latex", "\\newpage"), div }
  end
  return div
end

return { { Image = check_image, Figure = clean_figure, Div = start_page } }
