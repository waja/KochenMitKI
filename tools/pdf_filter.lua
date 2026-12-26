-- Pandoc filter for the release PDFs. It sees every image that Pandoc finds, so unlike
-- check_recipes.py it does not depend on how the image is written.

-- Fail for images from the disk, but allow images from the web.
function Image(image)
  local source = image.src:lower()
  if not source:match("^https?://") and not source:match("^data:") then
    error("local images are not supported: " .. image.src)
  end
end

-- LaTeX in Markdown is disabled, so this is the way to start a new page.
function Div(div)
  if div.classes:includes("newpage") then
    return pandoc.RawBlock("latex", "\\newpage")
  end
end
