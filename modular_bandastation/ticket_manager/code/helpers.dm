/// Sends message which bwoinks and also has window flashing effect
/proc/send_adminhelp_message(client/target, message)
	if(isnull(target))
		return

	if(target.prefs.toggles & SOUND_ADMINHELP)
		SEND_SOUND(target, sound('sound/effects/adminhelp.ogg'))

	window_flash(target, ignorepref = TRUE)
	to_chat(target, message, MESSAGE_TYPE_ADMINPM)
