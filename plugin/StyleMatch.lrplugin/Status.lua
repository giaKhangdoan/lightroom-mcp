local dialogs = import 'LrDialogs'
require('Bridge').start()
dialogs.message('Style Match', _G.styleMatchRunning and 'Bridge running' or 'Bridge stopped', 'info')
