-- An invented game's HUD script, for the framework's own client-script test (SIP-0118 R5.16).
-- It does what a product's client code does: builds its GUI under the local player, shows an
-- attribute, answers a key and a button, fires remotes, and plays a tween and a countdown when
-- the server says so. No product's: every name here was counted at zero in the private product.
local Players = game:GetService("Players")
local ReplicatedStorage = game:GetService("ReplicatedStorage")
local RunService = game:GetService("RunService")
local TweenService = game:GetService("TweenService")
local UserInputService = game:GetService("UserInputService")

local HeatRules = require(ReplicatedStorage:WaitForChild("Shared"):WaitForChild("HeatRules"))
local remotes = ReplicatedStorage:WaitForChild("Remotes")
local toggleBrew = remotes:WaitForChild("ToggleBrew")
local pour = remotes:WaitForChild("Pour")
local topUp = remotes:WaitForChild("TopUp")

local player = Players.LocalPlayer
local playerGui = player:WaitForChild("PlayerGui")

local EMPTY = UDim2.new(0, 0, 0, 12)
local FULL = UDim2.new(1, 0, 0, 12)

local hud = Instance.new("ScreenGui")
hud.Name = "KettleHud"
hud.ResetOnSpawn = false

local steamLabel = Instance.new("TextLabel")
steamLabel.Name = "SteamLabel"
steamLabel.Parent = hud

local brewPanel = Instance.new("Frame")
brewPanel.Name = "BrewPanel"
brewPanel.Visible = false
brewPanel.Parent = hud

local pourButton = Instance.new("TextButton")
pourButton.Name = "PourButton"
pourButton.Text = "Pour"
pourButton.Parent = brewPanel

local boilBar = Instance.new("Frame")
boilBar.Name = "BoilBar"
boilBar.Size = EMPTY
boilBar.Parent = hud

local coolingLabel = Instance.new("TextLabel")
coolingLabel.Name = "CoolingLabel"
coolingLabel.Visible = false
coolingLabel.Parent = hud

hud.Parent = playerGui

local function showHeat()
	steamLabel.Text = HeatRules.describe(player:GetAttribute("KettleHeat") or 0)
end
player:GetAttributeChangedSignal("KettleHeat"):Connect(showHeat)
showHeat()

-- B opens and closes the brew panel, unless the game already used the key (a chat box).
UserInputService.InputBegan:Connect(function(input, processed)
	if processed or input.KeyCode ~= Enum.KeyCode.B then
		return
	end
	brewPanel.Visible = not brewPanel.Visible
	toggleBrew:FireServer(brewPanel.Visible)
end)

-- One pour a second at most.
local cooldown = 0
RunService.Heartbeat:Connect(function(dt)
	cooldown = math.max(cooldown - dt, 0)
end)
pourButton.Activated:Connect(function()
	if cooldown > 0 then
		return
	end
	cooldown = 1
	pour:FireServer()
end)

-- The server tops the kettle up: the bar fills over half a second, then a notice counts the
-- cooling down and the bar empties.
topUp.OnClientEvent:Connect(function(seconds)
	local fill = TweenService:Create(boilBar, TweenInfo.new(0.5, Enum.EasingStyle.Linear), { Size = FULL })
	fill:Play()
	fill.Completed:Wait()
	coolingLabel.Visible = true
	for left = seconds, 1, -1 do
		coolingLabel.Text = "Cooling in " .. left .. " s"
		task.wait(1)
	end
	coolingLabel.Visible = false
	boilBar.Size = EMPTY
end)
