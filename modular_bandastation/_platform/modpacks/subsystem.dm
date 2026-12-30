SUBSYSTEM_DEF(modpacks)
	name = "Modpacks"
	init_stage = INITSTAGE_FIRST
	ss_flags = SS_NO_FIRE
	/// Loaded modpacks, `typepath -> /datum/modpack`, in dependency (initialization) order.
	var/list/datum/modpack/loaded_modpacks = list()

/datum/controller/subsystem/modpacks/Initialize()
	var/list/packages = init_subtypes_w_path_keys(/datum/modpack)
	var/validation_error = validate_modpacks(packages)
	if(validation_error)
		QDEL_LIST_ASSOC_VAL(packages)
		CRASH(validation_error)

	// Pick the first ready type each time, including newly unblocked types.
	var/list/pending = sort_list(assoc_to_keys(packages), GLOBAL_PROC_REF(cmp_typepaths_asc))
	while(length(pending))
		var/next_type
		for(var/modpack_type in pending)
			var/datum/modpack/package = packages[modpack_type]
			if(!length(package.dependencies - loaded_modpacks))
				next_type = modpack_type
				break
		if(!next_type)
			loaded_modpacks.Cut()
			QDEL_LIST_ASSOC_VAL(packages)
			CRASH("Missing or cyclic modpack dependencies: [jointext(pending, ", ")].")
		loaded_modpacks[next_type] = packages[next_type]
		pending -= next_type

	// Each phase runs over every modpack before the next one starts, so a modpack can rely on the previous phase of all others.
	var/fail_msg = run_modpack_phase("pre-initialize", TYPE_PROC_REF(/datum/modpack, pre_initialize))
	if(fail_msg)
		CRASH(fail_msg)
	fail_msg = run_modpack_phase("initialize", TYPE_PROC_REF(/datum/modpack, initialize))
	if(fail_msg)
		CRASH(fail_msg)
	fail_msg = run_modpack_phase("post-initialize", TYPE_PROC_REF(/datum/modpack, post_initialize))
	if(fail_msg)
		CRASH(fail_msg)

	return SS_INIT_SUCCESS

/// Returns the loaded instance of `modpack_type`, or null if it is not loaded.
/datum/controller/subsystem/modpacks/proc/get_modpack(modpack_type)
	return loaded_modpacks[modpack_type]

/// Returns TRUE if `modpack_type` is loaded.
/datum/controller/subsystem/modpacks/proc/is_loaded(modpack_type)
	return !isnull(loaded_modpacks[modpack_type])

/// Calls `phase_proc` on every loaded modpack in dependency order. Returns an error message on the first failure, null otherwise.
/datum/controller/subsystem/modpacks/proc/run_modpack_phase(phase_name, phase_proc)
	PRIVATE_PROC(TRUE)
	for(var/modpack_type in loaded_modpacks)
		var/datum/modpack/package = loaded_modpacks[modpack_type]
		var/fail_msg = call(package, phase_proc)()
		if(QDELETED(package))
			return "Modpack [modpack_type] was deleted during [phase_name]."
		if(fail_msg)
			return "Modpack [package.name] ([modpack_type]) failed to [phase_name]: [fail_msg]"
	return null

/// Check the instances before running any hooks. Only DM knows the final display names.
/datum/controller/subsystem/modpacks/proc/validate_modpacks(list/datum/modpack/packages)
	var/list/types_by_name = list()
	for(var/modpack_type in packages)
		var/datum/modpack/package = packages[modpack_type]
		if(QDELETED(package))
			return "Modpack [modpack_type] was deleted during construction."
		if(!istext(package.name) || !length(trim(package.name)))
			return "Modpack [modpack_type] has an empty name."
		if(types_by_name[package.name])
			return "Modpack [modpack_type] has a duplicate name \"[package.name]\", already used by [types_by_name[package.name]]."
		types_by_name[package.name] = modpack_type
	return null

GAME_VERB(/client, modpacks_list, "Modpacks List", "OOC")
	if(!mob || !SSmodpacks.initialized)
		return

	if(length(SSmodpacks.loaded_modpacks))
		. = "<hr><br><center><b><font size = 3>Список модификаций</font></b></center><br><hr><br>"
		for(var/modpack_type in SSmodpacks.loaded_modpacks)
			var/datum/modpack/M = SSmodpacks.loaded_modpacks[modpack_type]
			if(M.name)
				. += "<div class = 'statusDisplay'>"
				. += "<center><b>[M.name]</b></center>"

				if(M.desc || M.author)
					. += "<br>"
					if(M.desc)
						. += "<br>Описание: [M.desc]"
					if(M.author)
						. += "<br><i>Автор: [M.author]</i>"
				. += "</div><br>"

		var/datum/browser/popup = new(mob, "modpacks_list", "Список Модификаций", 480, 580)
		popup.set_content(.)
		popup.open()
	else
		to_chat(src, "Этот сервер не использует какие-либо модификации.")
