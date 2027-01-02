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

-- Return a path relative to the root of the repository without "." and "..", or nil for
-- a path outside of the repository.
local function resolve(path)
  local parts = {}
  for part in path:gmatch("[^/]+") do
    if part == ".." then
      if #parts == 0 then
        return nil
      end
      table.remove(parts)
    elseif part ~= "." then
      table.insert(parts, part)
    end
  end
  return table.concat(parts, "/")
end

-- The paths of the recipes in the release, and the position of each path, from 0.
local function read_recipes()
  local paths, positions = {}, {}
  local file = io.open("recipe_list.txt", "rb")
  if file then
    local position = 0
    for path in file:read("a"):gmatch("%Z+") do
      path = resolve(path)
      paths[position] = path
      positions[path] = position
      position = position + 1
    end
    file:close()
  end
  return paths, positions
end

local paths, positions = read_recipes()

-- Let a link in the recipe "source" to another recipe lead to its PDF, or to its page in
-- the collection. Other relative links, also to drafts, become text, as the PDFs lack
-- these files.
local function link_recipe(link, source, collection)
  local target = link.target
  if target:match("^%a[%w+.-]*:") or target:match("^//") or target:match("^#") then
    return nil
  end
  local path = target:gsub("[?#].*", ""):gsub("%%(%x%x)", function(code)
    return string.char(tonumber(code, 16))
  end)
  local recipe = source and not path:match("^/") and resolve(source:gsub("[^/]*$", "") .. path)
  local position = recipe and positions[recipe]
  if not position then
    return link.content
  end
  if collection then
    -- Pandoc adds this prefix to the identifiers of each file, see "--file-scope".
    link.target = "#combined__" .. position .. ".md__recipe-start"
    return link
  end
  local name = recipe:match("[^/]+$"):gsub("%.md$", ".pdf")
  -- LaTeX changes characters such as "#", "%" and spaces in the names of linked files,
  -- and GitHub renames attachments with spaces or umlauts.
  if name:match("[^%w._-]") then
    return link.content
  end
  link.target = name
  return link
end

-- The release workflow sets RECIPE_PATH for the PDF of a single recipe. In the
-- collection, Pandoc starts the identifier of every div with the file of the recipe, and
-- each recipe is in a div or starts with one.
local function link_recipes(doc)
  local source = os.getenv("RECIPE_PATH")
  local collection = not source
  for index, block in ipairs(doc.blocks) do
    if collection and block.t == "Div" then
      local position = block.identifier:match("^combined__(%d+)%.md")
      source = position and paths[tonumber(position)] or source
    end
    doc.blocks[index] = block:walk({
      Link = function(link)
        return link_recipe(link, source, collection)
      end,
    })
  end
  return doc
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

return {
  { Pandoc = link_recipes },
  { Image = check_image, Figure = clean_figure, Div = start_page },
}
