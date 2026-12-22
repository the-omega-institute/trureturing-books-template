-- Pandoc's MathML writer accepts TeX points in \hspace, but rejects metric
-- lengths. Convert physical units before writing, including math in titles.
local points = { mm = 72.27 / 25.4, cm = 72.27 / 2.54, ["in"] = 72.27 }

function Math(math)
  local text = math.text:gsub(
    [[(\+)hspace%s*{%s*([+-]?%d*%.?%d+)%s*(%a+)%s*}]],
    function(slashes, amount, unit)
      if #slashes % 2 == 1 and points[unit] then
        return slashes .. string.format("hspace{%.6fpt}", tonumber(amount) * points[unit])
      end
    end)
  -- Leave the upper argument for texmath to parse, including any nested groups.
  local arrow = text:find([[\xmapsto]], 1, true)
  if arrow then
    text = text:gsub([[(\+)xmapsto%s*(%b[])]], function(slashes, below)
      if #slashes % 2 == 1 then
        return slashes .. [[mapsto\limits_{]] .. below:sub(2, -2) .. "}^"
      end
    end)
  end
  if arrow or text:find([[\varprojlim]], 1, true) or text:find([[\hbox]], 1, true) then
    text = text:gsub([[(\+)([A-Za-z]+)()]], function(slashes, name, after)
      if #slashes % 2 == 0 then return end
      if name == "hbox" then return slashes .. "text" end
      if name == "xmapsto" and not text:match("^%s*%[", after) then return slashes .. [[mapsto\limits^]] end
      -- \mathop discards the contents of the composite base in texmath.
      if name == "varprojlim" then
        local stacked = math.mathtype == "DisplayMath" and text:match("^%s*[_^]", after)
        return slashes .. [[underset{\leftarrow}{\lim}]] .. (stacked and [[\limits]] or "")
      end
    end)
  end
  if text ~= math.text then
    math.text = text
    return math
  end
end
