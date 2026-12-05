-- An invented game's rule, for the framework's own client-script test (SIP-0118 R5.16). No
-- product's: every name here was counted at zero in the private product.
local HeatRules = {}

function HeatRules.band(heat)
	if heat >= 80 then
		return "boiling"
	elseif heat >= 30 then
		return "warm"
	end
	return "cold"
end

function HeatRules.describe(heat)
	return "Steam: " .. heat .. " (" .. HeatRules.band(heat) .. ")"
end

return HeatRules
