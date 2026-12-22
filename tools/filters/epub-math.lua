-- Pandoc's MathML writer accepts TeX points in \hspace, but rejects metric
-- lengths. Convert physical units before writing, including math in titles.
local points = { mm = 72.27 / 25.4, cm = 72.27 / 2.54, ["in"] = 72.27 }

-- Pandoc's LaTeX reader understands optional arguments, including ] protected
-- by braces and other labelled arrows nested inside the lower label.
local map_macro = [[\newcommand{\xmapsto}[2][]{\mapsto\limits_{#1}^{#2}}]]

local function expand_maps(text)
  local ok, doc = pcall(pandoc.read, map_macro .. "\n$$" .. text .. "$$", "latex")
  if ok and #doc.blocks == 1 and doc.blocks[1].t == "Para" then
    local items = doc.blocks[1].content
    if #items == 1 and items[1].t == "Math" then return items[1].text end
  end
  return text  -- Leave malformed input for the writer's conversion diagnostic.
end

function Math(math)
  local text = math.text:gsub(
    [[(\+)hspace%s*{%s*([+-]?%d*%.?%d+)%s*(%a+)%s*}]],
    function(slashes, amount, unit)
      if #slashes % 2 == 1 and points[unit] then
        return slashes .. string.format("hspace{%.6fpt}", tonumber(amount) * points[unit])
      end
    end)
  if text:find([[\xmapsto]], 1, true) or text:find([[\varprojlim]], 1, true) or text:find([[\hbox]], 1, true) then
    local optional = false
    text = text:gsub([[(\+)([A-Za-z]+)()]], function(slashes, name, after)
      if #slashes % 2 == 0 then return end
      if name == "hbox" then return slashes .. "text" end
      if name == "xmapsto" then
        -- A plain upper label needs no empty lower script, even in a mixed formula.
        if not text:match("^%s*%[", after) then return slashes .. [[mapsto\limits^]] end
        optional = true
      end
      -- \mathop discards the contents of the composite base in texmath.
      if name == "varprojlim" then
        local stacked = math.mathtype == "DisplayMath" and text:match("^%s*[_^]", after)
        return slashes .. [[underset{\leftarrow}{\lim}]] .. (stacked and [[\limits]] or "")
      end
    end)
    if optional then text = expand_maps(text) end
  end
  if text ~= math.text then
    math.text = text
    return math
  end
end
