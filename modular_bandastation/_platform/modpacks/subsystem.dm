SUBSYSTEM_DEF(modpacks)
	name = "Modpacks"
	init_stage = INITSTAGE_FIRST
	ss_flags = SS_NO_FIRE
	/// Loaded modpacks, `typepath -> /datum/modpack`, in dependency (initialization) order.
	var/list/datum/modpack/loaded_modpacks = list()

/datum/controller/subsystem/modpacks/Initialize()
	var/list/datum/modpack/all_modpacks = list()
	for(var/datum/modpack/modpack_type as anything in subtypesof(/datum/modpack))
		if(initial(modpack_type.abstract_type) == modpack_type)
			continue
		all_modpacks += new modpack_type

	var/list/errors = list()
	var/list/datum/modpack/ordered_modpacks = resolve_modpack_order(all_modpacks, errors)
	if(isnull(ordered_modpacks))
		CRASH("Modpack validation failed:\n[jointext(errors, "\n")]")

	for(var/datum/modpack/package as anything in ordered_modpacks)
		loaded_modpacks[package.type] = package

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

/**
 * Validates modpacks and sorts them so that every modpack comes after its dependencies.
 *
 * Does not crash: every problem found is appended to `out_errors`.
 * Ties are broken by typepath text, so the order is deterministic.
 *
 * Arguments:
 * * packages - list of `/datum/modpack` instances to validate and sort
 * * out_errors - list that receives human-readable error messages
 *
 * Returns the sorted list of modpacks, or null if any error was found.
 */
/datum/controller/subsystem/modpacks/proc/resolve_modpack_order(list/datum/modpack/packages, list/out_errors)
	if(!islist(out_errors))
		out_errors = list()
	if(!islist(packages))
		out_errors += "Modpacks must be passed as a list."
		return null
	var/initial_error_count = length(out_errors)

	/// "[type]" -> modpack
	var/list/packages_by_key = list()
	/// name -> "[type]"
	var/list/keys_by_name = list()
	for(var/datum/modpack/package as anything in packages)
		if(!istype(package, /datum/modpack))
			out_errors += "Invalid modpack entry: [isnull(package) ? "null" : package]."
			continue
		if(QDELETED(package))
			out_errors += "Modpack [package.type] is queued for deletion."
			continue
		if(package.type == /datum/modpack)
			out_errors += "The base [/datum/modpack] type cannot be loaded as a modpack."
			continue
		var/key = "[package.type]"
		if(packages_by_key[key])
			out_errors += "Duplicate modpack type [key]."
			continue
		packages_by_key[key] = package
		if(!istext(package.name) || !length(trim(package.name)))
			out_errors += "Modpack [key] has an empty name."
		else if(keys_by_name[package.name])
			out_errors += "Modpack [key] has a duplicate name \"[package.name]\", already used by [keys_by_name[package.name]]."
		else
			keys_by_name[package.name] = key

	/// "[type]" -> number of dependencies not yet placed in the order
	var/list/pending_dependency_counts = list()
	/// "[type]" -> list of "[type]" of modpacks that depend on it
	var/list/dependents_by_key = list()
	for(var/key in packages_by_key)
		var/datum/modpack/package = packages_by_key[key]
		pending_dependency_counts[key] = 0
		if(isnull(package.dependencies))
			continue
		if(!islist(package.dependencies))
			out_errors += "Modpack [key] has non-list dependencies."
			continue
		var/list/seen_dependencies = list()
		for(var/dependency_type in package.dependencies)
			if(!ispath(dependency_type, /datum/modpack) || dependency_type == /datum/modpack)
				out_errors += "Modpack [key] has an invalid dependency: [isnull(dependency_type) ? "null" : dependency_type]."
				continue
			var/dependency_key = "[dependency_type]"
			if(dependency_key == key)
				out_errors += "Modpack [key] depends on itself."
				continue
			if(seen_dependencies[dependency_key])
				out_errors += "Modpack [key] lists dependency [dependency_key] more than once."
				continue
			seen_dependencies[dependency_key] = TRUE
			var/datum/modpack/dependency = packages_by_key[dependency_key]
			if(!dependency)
				out_errors += "Modpack [key] depends on [dependency_key], which is not loaded."
				continue
			if(!package.can_disable && dependency.can_disable)
				out_errors += "Modpack [key] cannot be disabled, but depends on [dependency_key], which can be disabled."
			pending_dependency_counts[key]++
			if(!dependents_by_key[dependency_key])
				dependents_by_key[dependency_key] = list()
			dependents_by_key[dependency_key] += key

	// Kahn's algorithm, always taking the lexicographically smallest ready typepath.
	var/list/ready_keys = list()
	for(var/key in pending_dependency_counts)
		if(!pending_dependency_counts[key])
			ready_keys += key
	var/list/datum/modpack/ordered_modpacks = list()
	while(length(ready_keys))
		ready_keys = sort_list(ready_keys)
		var/key = ready_keys[1]
		ready_keys.Cut(1, 2)
		pending_dependency_counts -= key
		ordered_modpacks += packages_by_key[key]
		for(var/dependent_key in dependents_by_key[key])
			pending_dependency_counts[dependent_key]--
			if(!pending_dependency_counts[dependent_key])
				ready_keys += dependent_key

	if(length(pending_dependency_counts))
		out_errors += "Dependency cycle detected between modpacks: [jointext(sort_list(assoc_to_keys(pending_dependency_counts)), ", ")]."

	if(length(out_errors) > initial_error_count)
		return null
	return ordered_modpacks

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
