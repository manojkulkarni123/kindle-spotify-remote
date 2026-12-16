-- Runs the dashboard server on this Kindle only while the dashboard is open.
-- Delete this file to switch it off.
local userpatch = require("userpatch")
local UIManager = require("ui/uimanager")
local InfoMessage = require("ui/widget/infomessage")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")

local SH = "/bin/sh /mnt/us/kindle-dash/dash.sh "
local NUDGE = "/tmp/kindle-dash/nudge"
local opened_once = false  -- the dashboard opens by itself once per KOReader start, not after every book
local active               -- the plugin instance that owns the running server

local function http_get(path, key, timeout)
    local http, ltn12 = require("socket.http"), require("ltn12")
    local old, out = http.TIMEOUT, {}
    http.TIMEOUT = timeout or 1
    local ok, code = http.request{ url = "http://127.0.0.1:8787" .. path, sink = ltn12.sink.table(out),
                                   headers = { ["access-token"] = key } }
    http.TIMEOUT = old
    return ok == 1 and code == 200 and table.concat(out) or nil
end

local function server_start()
    os.execute("DASH_PARENT=$PPID " .. SH .. "start")
end

local function server_stop()
    os.execute(SH .. "stop")
end

local function patch(Trmnl)
    if Trmnl.kindle_dash then return end
    Trmnl.kindle_dash = true
    local o_start, o_stop, o_suspend, o_resume = Trmnl.startAutoRefresh, Trmnl.stopAutoRefresh, Trmnl.onSuspend, Trmnl.onResume
    local o_online, o_toggle, o_interactive, o_menu =
        Trmnl.whenOnline, Trmnl.createAutoRefreshToggle, Trmnl.onTrmnlStartInteractive, Trmnl.addToMainMenu

    -- start the server if needed, wait until it answers, then carry on
    function Trmnl:withServer(cb)
        if http_get("/health") then return cb() end
        if self.dash_wait then return end
        server_start()
        local msg = InfoMessage:new{ text = "Starting dashboard…" }
        UIManager:show(msg)
        local tries = 0
        self.dash_wait = function()
            tries = tries + 1
            if http_get("/health") then
                self.dash_wait = nil
                UIManager:close(msg)
                cb()
            elseif tries >= 45 then
                self.dash_wait = nil
                UIManager:close(msg)
                server_stop()
                UIManager:show(InfoMessage:new{ text = "The dashboard server didn't start.\nDetails: /tmp/kindle-dash/log" })
            else
                UIManager:scheduleIn(1, self.dash_wait)
            end
        end
        self.dash_msg = msg
        UIManager:scheduleIn(1, self.dash_wait)
    end

    function Trmnl:dashWatch()
        local last = lfs.attributes(NUDGE, "modification")
        if self.dash_poll then UIManager:unschedule(self.dash_poll) end
        self.dash_poll = function()
            if not self.auto_refresh_enabled then return end
            local at = lfs.attributes(NUDGE, "modification")
            if at and at ~= last then
                last = at
                self:fetchAndDisplay()
            end
            UIManager:scheduleIn(4, self.dash_poll)
        end
        UIManager:scheduleIn(4, self.dash_poll)
    end

    function Trmnl:startAutoRefresh()
        local by_hand = self.dash_by_hand
        self.dash_by_hand = nil
        if not by_hand then
            if opened_once then
                self.auto_refresh_enabled = false
                return
            end
        end
        opened_once = true
        active = self
        self:withServer(function()
            o_start(self)
            self:dashWatch()
        end)
    end

    function Trmnl:dashCancelWait()
        if self.dash_wait then
            UIManager:unschedule(self.dash_wait)
            UIManager:close(self.dash_msg)
            self.dash_wait = nil
        end
    end

    function Trmnl:stopAutoRefresh()
        self:dashCancelWait()
        if self.dash_poll then UIManager:unschedule(self.dash_poll); self.dash_poll = nil end
        self:dashSpinStop()
        o_stop(self)
        if active == self then
            active = nil
            server_stop()
        end
    end

    function Trmnl:onSuspend()
        self:dashSpinStop()
        self:dashCancelWait()
        o_suspend(self)
        if active == self then
            if self.dash_poll then UIManager:unschedule(self.dash_poll) end
            server_stop()
        end
    end

    function Trmnl:onResume()
        if active ~= self then return o_resume(self) end
        self:withServer(function()
            if self.auto_refresh_enabled then
                o_resume(self)
            else  -- it went to sleep before the dashboard had opened
                o_start(self)
            end
            self:dashWatch()
        end)
    end

    -- the server is on this device: no need to wait for Wi-Fi to settle, or for Wi-Fi at all
    -- (withServer also restarts the server if it ever died)
    function Trmnl:_doFetchAndDisplay()
        active = active or self
        self:withServer(function() self:_performFetch() end)
    end
    function Trmnl:whenOnline(cb)
        local done = false
        local function once() if not done then done = true; cb() end end
        o_online(self, once)  -- switches Wi-Fi on in the background when it is off
        once()
    end

    function Trmnl:createAutoRefreshToggle()
        local item = o_toggle(self)
        local cb = item.callback
        item.callback = function(...)
            self.dash_by_hand = true
            return cb(...)
        end
        return item
    end
    function Trmnl:onTrmnlStartInteractive()
        self.dash_by_hand = true
        return o_interactive(self)
    end

    function Trmnl:addToMainMenu(items)
        o_menu(self, items)
        table.insert(items.trmnl.sub_item_table, 4, {
            text = "Open studio on phone",
            callback = function() self:openStudio() end,
        })
    end

    -- show a QR code for the studio; it closes by itself after 10 minutes without use
    function Trmnl:openStudio()
        self:withServer(function()
            local url = http_get("/kindle/studio", self.settings.api_key, 5)
            if not url then
                UIManager:show(InfoMessage:new{ text = "Turn on Wi-Fi first." })
                return
            end
            active = active or self
            if not self.auto_refresh_enabled then  -- opened from the menu: stop the server once the studio closes
                local function check()
                    if active ~= self or self.auto_refresh_enabled then return end
                    if lfs.attributes("/tmp/kindle-dash/studio", "modification") then
                        UIManager:scheduleIn(60, check)
                    else
                        active = nil
                        server_stop()
                    end
                end
                UIManager:scheduleIn(60, check)
            end
            local Screen = require("device").screen
            local size = math.floor(math.min(Screen:getWidth(), Screen:getHeight()) * 0.8)
            UIManager:show(require("ui/widget/qrmessage"):new{ text = url, width = size, height = size })
        end)
    end

    -- spin the record: swap only the label's square, using the e-ink screen's fast black and white mode
    local o_display, o_fetch = Trmnl.displayImage, Trmnl.fetchScreenMetadata
    function Trmnl:fetchScreenMetadata()
        local response, reason = o_fetch(self)
        self.dash_spin_info = type(response) == "table" and response.spin or nil
        self.dash_live_info = type(response) == "table" and response.live or nil
        return response, reason
    end
    function Trmnl:dashSpinStop()
        if self.dash_spin then UIManager:unschedule(self.dash_spin); self.dash_spin = nil end
    end
    -- when a menu or message closes, KOReader repaints the whole picture: put the latest part back on top of it
    local function keep(widget, info, part)
        local o_paint = widget.paintTo
        if not o_paint then return end
        widget.paintTo = function(w, bb, x, y)
            o_paint(w, bb, x, y)
            local p = part()
            if p then bb:blitFrom(p, info.x, info.y, 0, 0, info.w or info.size, info.h or info.size) end
        end
    end

    -- a part of the picture that changes by itself, such as the timer: ask the server for it when it is due
    function Trmnl:dashLive(info)
        local Screen, Blitbuffer = require("device").screen, require("ffi/blitbuffer")
        local widget, now, misses = self.image_widget, nil, 0
        keep(widget, info, function() return now end)
        self.dash_spin = function()
            if self.image_widget ~= widget then return end
            local wait = 1  -- under a menu: look again in a second
            if UIManager:getTopmostVisibleWidget() == widget then
                local data = http_get("/kindle/live", self.settings.api_key, 5)
                local nl = data and data:find("\n", 1, true)
                local due = nl and tonumber(data:sub(1, nl - 1))
                if due and #data - nl == info.w * info.h then
                    local old = now
                    now = Blitbuffer.fromstring(info.w, info.h, Blitbuffer.TYPE_BB8, data:sub(nl + 1), info.w)
                    if old then old:free() end
                    Screen.bb:blitFrom(now, info.x, info.y, 0, 0, info.w, info.h)
                    Screen:refreshUI(info.x, info.y, info.w, info.h)
                    wait, misses = math.max(1, due), 0
                elseif due then
                    return  -- it ended: the server asks for a new picture
                else
                    misses = misses + 1
                    if misses > 5 then return self:fetchAndDisplay() end  -- this restarts the server if it died
                    wait = 2
                end
            end
            UIManager:scheduleIn(wait, self.dash_spin)
        end
        UIManager:scheduleIn(info.next, self.dash_spin)
    end

    function Trmnl:displayImage(path)
        self:dashSpinStop()
        local shown = o_display(self, path)
        local live = self.dash_live_info
        if shown ~= false and live then
            local Screen = require("device").screen
            if Screen:getWidth() == live.sw and Screen:getHeight() == live.sh then self:dashLive(live) end
            return shown
        end
        local info = self.dash_spin_info
        local Screen = require("device").screen
        if shown == false or not info or Screen:getWidth() ~= info.sw or Screen:getHeight() ~= info.sh then return shown end
        local Blitbuffer = require("ffi/blitbuffer")
        local widget, size, step = self.image_widget, info.size, info.ms / 1000
        local frames, i, turns = nil, 0, 0
        keep(widget, info, function() return frames and frames[i + 1] end)
        self.dash_spin = function()
            if self.image_widget ~= widget then return end
            if not frames then
                local f = io.open(info.file, "rb")
                local data = f and f:read("*all")
                if f then f:close() end
                if data and #data == size * size * info.n then
                    frames = {}
                    for k = 1, info.n do
                        frames[k] = Blitbuffer.fromstring(size, size, Blitbuffer.TYPE_BB8, data:sub((k - 1) * size * size + 1, k * size * size), size)
                    end
                end
            elseif UIManager:getTopmostVisibleWidget() == widget then  -- paused under pop-ups and menus
                i = i + 1
                if i == info.n then i, turns = 0, turns + 1 end
                Screen.bb:blitFrom(frames[i + 1], info.x, info.y, 0, 0, size, size)
                if i == 0 and turns % 10 == 0 then
                    Screen:refreshUI(info.x, info.y, size, size)  -- wipes off ghosting
                else
                    Screen:refreshA2(info.x, info.y, size, size)
                end
            end
            UIManager:scheduleIn(frames and step or 0.5, self.dash_spin)
        end
        UIManager:scheduleIn(1, self.dash_spin)
        return shown
    end

    local o_action = Trmnl.sendAction
    function Trmnl:sendAction(params)
        if params.a == "studio" then return self:openStudio() end
        return o_action(self, params)
    end
end

userpatch.registerPatchPluginFunc("trmnl", function(plugin)
    local ok, err = pcall(patch, plugin)
    if not ok then logger.err("kindle-dash patch failed:", err) end
end)
