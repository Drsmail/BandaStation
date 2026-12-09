/**
 * Declarative description of a modpack.
 *
 * Every non-abstract subtype is instantiated by [SSmodpacks][/datum/controller/subsystem/modpacks],
 * validated, sorted by its [dependencies][/datum/modpack/var/dependencies] and initialized in that order.
 */
/datum/modpack
	abstract_type = /datum/modpack
	/// Unique human-readable name of the modpack. Shown in the modpacks list verb.
	var/name
	/// Short description of the modpack. Shown in the modpacks list verb.
	var/desc
	/// Authors of the modpack.
	var/author
	/**
	 * Typepaths of `/datum/modpack` subtypes this modpack depends on.
	 *
	 * Dependencies must be compiled before this modpack (included earlier in `modular_bandastation.dme`)
	 * and are initialized strictly before it.
	 */
	var/list/dependencies = list()
	/**
	 * Whether the modpack may be excluded with the `-DDISABLE_MODPACK_<UPPER_ID>` compile flag.
	 *
	 * `FALSE` for legacy modpacks, `TRUE` for new plug-and-play modpacks.
	 * A modpack that cannot be disabled must not depend on one that can.
	 */
	var/can_disable = FALSE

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
