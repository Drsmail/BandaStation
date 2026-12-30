/// Runtime description and initialization hooks.
/datum/modpack
	abstract_type = /datum/modpack
	/// Unique human-readable name of the modpack. Shown in the modpacks list verb.
	var/name
	/// Short description of the modpack. Shown in the modpacks list verb.
	var/desc
	/// Authors of the modpack.
	var/author
	/// Direct dependencies as typepaths.
	var/list/dependencies = list()

/// First init phase. Returns an error message on failure, null otherwise.
/datum/modpack/proc/pre_initialize()
	if(!name)
		return "Modpack name is unset."

/// Second init phase, runs after every modpack has passed `pre_initialize()`. Returns an error message on failure, null otherwise.
/datum/modpack/proc/initialize()
	return

/// Third init phase, runs after every modpack has passed `initialize()`. Returns an error message on failure, null otherwise.
/datum/modpack/proc/post_initialize()
	return
