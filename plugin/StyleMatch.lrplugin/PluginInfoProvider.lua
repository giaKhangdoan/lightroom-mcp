return {
    sectionsForTopOfDialog = function(view)
        return { { title = 'Style Match', view:static_text {
            title = _G.styleMatchRunning and 'Bridge running' or 'Bridge stopped',
        } } }
    end,
}
