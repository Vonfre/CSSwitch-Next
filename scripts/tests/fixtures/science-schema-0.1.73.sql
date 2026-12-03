-- Schema only, from installed Science 0.1.73. No user records.
CREATE TABLE "__drizzle_migrations" (
			id SERIAL PRIMARY KEY,
			hash text NOT NULL,
			created_at numeric
		);
CREATE TABLE `agent_skill_assignments` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`skill_id` text(36) NOT NULL,
	`agent_name` text(255) NOT NULL,
	`user_id` text(255) NOT NULL,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`skill_id`) REFERENCES `custom_skills`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `agents` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`name` text(255) NOT NULL,
	`url` text(512) NOT NULL,
	`description` text,
	`parameters` text,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `anthropic_api_keys` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`encrypted_api_key` text NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `artifact_dependencies` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`artifact_version_id` text(36) NOT NULL,
	`depends_on_version_id` text(36) NOT NULL,
	`reference_name` text(255),
	`created_at` integer NOT NULL,
	FOREIGN KEY (`artifact_version_id`) REFERENCES `artifact_versions`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`depends_on_version_id`) REFERENCES `artifact_versions`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `artifact_folders` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`project_id` text(255) NOT NULL,
	`parent_id` text(36),
	`name` text(255) NOT NULL,
	`sort_order` integer NOT NULL,
	`root_frame_id` text(36),
	`is_conversation_folder` integer NOT NULL,
	`is_user_uploads_folder` integer NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`project_id`) REFERENCES `projects`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`parent_id`) REFERENCES `artifact_folders`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE set null
);
CREATE TABLE `artifact_versions` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`artifact_id` text(36) NOT NULL,
	`version_number` integer NOT NULL,
	`frame_id` text(36),
	`content_type` text(100) NOT NULL,
	`size_bytes` integer NOT NULL,
	`checksum` text(64) NOT NULL,
	`storage_path` text(512) NOT NULL,
	`created_at` integer NOT NULL,
	`extracted_code` text,
	`code_description` text,
	`lineage_messages` text,
	`agent_name` text(255),
	`language` text(50),
	`is_intermediate` integer NOT NULL,
	`dependency_mappings` text,
	`environment_snapshot` text,
	`annotations` text,
	`parent_version_id` text(36), `lineage_snapshot_hash` text(64), `env_snapshot_hash` text(64), `producing_cell_id` text(36), `cell_sources` text, `is_checkpoint` integer DEFAULT 0,
	FOREIGN KEY (`artifact_id`) REFERENCES `artifacts`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `artifacts` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`project_id` text(255) NOT NULL,
	`root_frame_id` text(36) NOT NULL,
	`frame_id` text(36),
	`filename` text(255) NOT NULL,
	`created_at` integer NOT NULL,
	`latest_version_id` text(36),
	`is_user_upload` integer NOT NULL,
	`is_ephemeral` integer NOT NULL,
	`folder_id` text(36),
	`sort_order` integer NOT NULL,
	`priority` text(20) DEFAULT 'unknown' NOT NULL, superseded_by_artifact_id text, `consumed_at` integer, `is_branch_mint` integer DEFAULT false NOT NULL, `agent_rename_history` text, `retention` text,
	FOREIGN KEY (`project_id`) REFERENCES `projects`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`latest_version_id`) REFERENCES `artifact_versions`(`id`) ON UPDATE no action ON DELETE set null,
	FOREIGN KEY (`folder_id`) REFERENCES `artifact_folders`(`id`) ON UPDATE no action ON DELETE set null
);
CREATE TABLE `cloud_credentials` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`provider` text(16) NOT NULL,
	`name` text(128) NOT NULL,
	`credential_type` text(32) NOT NULL,
	`encrypted_credentials` text NOT NULL,
	`encrypted_refresh_token` text,
	`token_expires_at` integer,
	`default_bucket` text(512),
	`region` text(64),
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `compaction_archives` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`frame_id` text(36) NOT NULL,
	`compaction_index` integer NOT NULL,
	`message_count` integer NOT NULL,
	`token_count` integer,
	`summary` text NOT NULL,
	`messages` text NOT NULL,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `custom_agent_prompts` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`agent_name` text(255) NOT NULL,
	`prompt_text` text NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `custom_mcp_servers` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`name` text(64) NOT NULL,
	`description` text(1024),
	`url` text(2048) NOT NULL,
	`transport` text(32) NOT NULL,
	`oauth_server_url` text(2048),
	`client_id` text(255),
	`scopes` text(1024),
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
, source text DEFAULT 'custom' NOT NULL, `headers_helper` text, `resource_identifier` text(2048));
CREATE TABLE `custom_skills` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`name` text(64) NOT NULL,
	`description` text(1024) NOT NULL,
	`content` text NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `events` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`frame_id` text(36) NOT NULL,
	`event_type` text(50) NOT NULL,
	`payload` text,
	`timestamp` integer NOT NULL,
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `frames` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`parent_frame_id` text(36),
	`root_frame_id` text(36),
	`agent_name` text(255) NOT NULL,
	`status` text(50) NOT NULL,
	`input_data` text,
	`output_data` text,
	`context_data` text,
	`model` text(255),
	`effort` text(20),
	`input_tokens` integer,
	`output_tokens` integer,
	`total_cost` real,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	`completed_at` integer,
	`project_id` text(255),
	`name` text(255),
	`conversation_type` text(50) NOT NULL,
	`artifact_id` text(36),
	`task_summary` text,
	`mentioned_artifact_ids` text,
	`specialists_used` text,
	`is_hidden` integer, status_description text, compute_enabled TEXT, `delegate_name` text(255), `cache_read_tokens` integer, `cache_write_tokens` integer, `last_user_message_at` integer, last_extract_msg_idx integer, `root_seq` integer DEFAULT 0 NOT NULL, `aux_input_tokens` integer, `aux_output_tokens` integer, `aux_cache_read_tokens` integer, `aux_cache_write_tokens` integer, `aux_cost` real, `token_class_usage` text, `starred_at` integer, `compute_route` text,
	FOREIGN KEY (`parent_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE set null,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE set null,
	FOREIGN KEY (`project_id`) REFERENCES `projects`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `mcp_agent_assignments` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`mcp_server_id` text(36) NOT NULL,
	`agent_name` text(255) NOT NULL,
	`user_id` text(255) NOT NULL,
	`created_at` integer NOT NULL, "excluded_tools" text NOT NULL DEFAULT '[]',
	FOREIGN KEY (`mcp_server_id`) REFERENCES `custom_mcp_servers`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `notes` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`project_id` text(255) NOT NULL,
	`user_id` text(255) NOT NULL,
	`target_type` text(50) NOT NULL,
	`target_frame_id` text(36) NOT NULL,
	`target_message_index` integer,
	`target_artifact_id` text(512),
	`content` text NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`project_id`) REFERENCES `projects`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`target_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `notifications` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`sender_frame_id` text(36) NOT NULL,
	`recipient_frame_id` text(36) NOT NULL,
	`root_frame_id` text(36) NOT NULL,
	`notification_type` text(50) NOT NULL,
	`payload` text,
	`read_at` integer,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`sender_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`recipient_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `oauth_tokens` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`mcp_server_id` text(36) NOT NULL,
	`encrypted_access_token` text NOT NULL,
	`encrypted_refresh_token` text,
	`token_type` text(32) NOT NULL,
	`expires_at` integer,
	`scopes` text(1024),
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL, `client_id` text(255),
	FOREIGN KEY (`mcp_server_id`) REFERENCES `custom_mcp_servers`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `projects` (
	`id` text(255) PRIMARY KEY NOT NULL,
	`name` text(255),
	`description` text,
	`context` text,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	`user_id` text(255),
	`uploads_frame_id` text(36), `memory_enabled` integer, `archived_at` integer, `artifacts_rev` integer DEFAULT 0 NOT NULL, `default_use_case_id` text,
	FOREIGN KEY (`uploads_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE set null
);
CREATE TABLE `user_secrets` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`name` text(128) NOT NULL,
	`provider` text(16) NOT NULL,
	`encrypted_value` text NOT NULL,
	`credential_type` text(32),
	`buckets` text,
	`region` text(64),
	`description` text(256),
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `host_grants` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`host_path` text(4096) NOT NULL,
	`mount_name` text(255) NOT NULL,
	`created_at` integer NOT NULL
, mode text NOT NULL DEFAULT 'ro');
CREATE TABLE `content_snapshots` (
	`hash` text(64) PRIMARY KEY NOT NULL,
	`content` text NOT NULL,
	`size_bytes` integer NOT NULL,
	`created_at` integer NOT NULL
);
CREATE TABLE `execution_log` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`frame_id` text(36) NOT NULL,
	`cell_index` integer NOT NULL,
	`kernel_id` text(36) NOT NULL,
	`conda_env` text(255) NOT NULL,
	`language` text(16) NOT NULL,
	`source` text NOT NULL,
	`stdout` text,
	`stderr` text,
	`exit_status` text(16) NOT NULL,
	`created_at` integer NOT NULL,
	`files_written` text,
	`error_lineno` integer, `kernel_kind` text(16), `origin` text DEFAULT 'agent' NOT NULL, `detection` text, `files_read` text, `user_intervention` text,
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `host_call_log` (
	`id` integer PRIMARY KEY AUTOINCREMENT NOT NULL,
	`execution_log_id` text(36) NOT NULL,
	`seq` integer NOT NULL,
	`method` text(64) NOT NULL,
	`args_json` text NOT NULL,
	`derivable` integer DEFAULT 0 NOT NULL,
	`data_inline` text,
	`data_ref` text,
	`error` text,
	`bytes` integer NOT NULL,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`execution_log_id`) REFERENCES `execution_log`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `directory_attachments` (
	`server_uuid` text(36) NOT NULL,
	`agent_name` text(255) NOT NULL,
	`user_id` text(255) NOT NULL,
	`created_at` integer NOT NULL, "excluded_tools" text NOT NULL DEFAULT '[]',
	PRIMARY KEY(`server_uuid`, `agent_name`, `user_id`)
);
CREATE TABLE `mcp_tool_grants` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`server_id` text(255) NOT NULL,
	`tool_name` text(255) NOT NULL,
	`decision` text NOT NULL,
	`created_at` integer NOT NULL
);
CREATE TABLE `compute_usage` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`job_id` text(255) NOT NULL,
	`environment` text(64) NOT NULL,
	`tier_type` text(8) NOT NULL,
	`provider` text(64) NOT NULL,
	`frame_id` text(36),
	`project_id` text(36),
	`started_at` integer NOT NULL,
	`ended_at` integer,
	`expires_at` integer
, `client_uuid` text(36), `remote_workdir` text(512), `remote_handle` text, `state` text(16) DEFAULT 'pending' NOT NULL, `output_specs` text, submit_cell_id text(36), intent text(512), hardware_details text(32), root_frame_id text(36), result text, origin_tool_use_id text, harvest_log_identity text);
CREATE TABLE `user_agents` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`name` text(32) NOT NULL,
	`display_name` text(255) NOT NULL,
	`description` text NOT NULL,
	`system_prompt` text NOT NULL,
	`icon_key` text(64) DEFAULT 'lightning' NOT NULL,
	`color_key` text(64) DEFAULT 'accent-main' NOT NULL,
	`tags` text DEFAULT '[]' NOT NULL,
	`skill_names` text DEFAULT '[]' NOT NULL,
	`enabled` integer DEFAULT true NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
, `skill_tombstones` text DEFAULT '[]' NOT NULL, `connector_tombstones` text DEFAULT '[]' NOT NULL, unrestricted INTEGER NOT NULL DEFAULT 0, `created_by` text, `created_in_frame_id` text, `created_in_project_id` text, `modified_by` text, `modified_in_frame_id` text, `modified_in_project_id` text, `modified_at` integer);
CREATE TABLE `bundled_agent_settings` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`agent_name` text(255) NOT NULL,
	`enabled` integer DEFAULT true NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `compute_providers` (
	`name` text(128) PRIMARY KEY NOT NULL,
	`family` text(16) NOT NULL,
	`memory_md` text DEFAULT '' NOT NULL,
	`environments` text DEFAULT '[]' NOT NULL,
	`memory_rev` integer DEFAULT 0 NOT NULL,
	`scratch_root` text(512),
	`scheduler` text(16),
	`probed_at` integer,
	`data_roots` text DEFAULT '[]' NOT NULL,
	`ssh_overrides` text
, `max_concurrent_jobs` integer, `max_timeout_sec` integer, `enabled` integer DEFAULT true NOT NULL, scratch_root_source text NOT NULL DEFAULT 'probe', home text, scratch_root_revalidate_failed_at integer, infer_config text, `app_name` text, `prior_app_names` text, `egress_policy` text, `modal_environment` text, `app_url` text, `priority` integer);
CREATE TABLE `poller_lease` (
	`provider` text(128) PRIMARY KEY NOT NULL,
	`holder` text(64) NOT NULL,
	`expires_at` integer NOT NULL
);
CREATE TABLE `capability_settings` (
	`user_id` text(255) NOT NULL,
	`kind` text(32) NOT NULL,
	`key` text(255) NOT NULL,
	`enabled` integer DEFAULT true NOT NULL,
	`updated_at` integer NOT NULL,
	PRIMARY KEY(`user_id`, `kind`, `key`)
);
CREATE TABLE `memories` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`body` text NOT NULL,
	`subject_project_id` text(255),
	`subject_artifact_id` text(36),
	`subject_version_id` text(36),
	`subject_frame_id` text(36),
	`source_frame_id` text(36),
	`origin` text NOT NULL,
	`evidence` text DEFAULT 'stated' NOT NULL,
	`superseded_by` text(36),
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	`last_surfaced_at` integer, `category_id` text(36) REFERENCES memory_categories(`id`) ON DELETE SET NULL, `use_case_id` text, `use_case_program` text,
	FOREIGN KEY (`subject_project_id`) REFERENCES `projects`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`subject_artifact_id`) REFERENCES `artifacts`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`subject_version_id`) REFERENCES `artifact_versions`(`id`) ON UPDATE no action ON DELETE set null,
	FOREIGN KEY (`subject_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE set null,
	FOREIGN KEY (`source_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE set null,
	FOREIGN KEY (`superseded_by`) REFERENCES `memories`(`id`) ON UPDATE no action ON DELETE set null
);
CREATE TABLE `session_claims` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`root_frame_id` text(36) NOT NULL,
	`frame_id` text(36) NOT NULL,
	`step_id` text(255),
	`claim_text` text NOT NULL,
	`entities` text,
	`source` text(32) NOT NULL,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `frame_messages` (
	`frame_id` text(36) NOT NULL,
	`idx` integer NOT NULL,
	`msg_json` text NOT NULL, `msg_uuid` TEXT,
	PRIMARY KEY(`frame_id`, `idx`),
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `transcript_annotations` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`root_frame_id` text(36) NOT NULL,
	`message_uuid` text(36),
	`message_index` integer NOT NULL,
	`block_index` integer DEFAULT 0 NOT NULL,
	`source` text NOT NULL,
	`tool_name` text(255),
	`anchor_text` text NOT NULL,
	`start_offset` integer,
	`end_offset` integer,
	`kind` text NOT NULL,
	`note` text DEFAULT '' NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL, `origin` text DEFAULT 'user' NOT NULL, `read_at` integer, `anchor_prefix` text, `frame_id` text(36) REFERENCES frames(id) ON DELETE cascade,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `memory_categories` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`name` text(64) NOT NULL,
	`name_lower` text(64) NOT NULL,
	`guidance` text NOT NULL,
	`auto_recall` integer DEFAULT true NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `frame_read_cursors` (
	`root_frame_id` text(36) PRIMARY KEY NOT NULL,
	`message_uuid` text(36),
	`message_index` integer NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `queued_user_messages` (
	`seq` integer PRIMARY KEY NOT NULL,
	`frame_id` text(36) NOT NULL,
	`payload` text NOT NULL,
	`intent_id` text NOT NULL,
	`state` text DEFAULT 'queued' NOT NULL,
	`resolved_at` integer,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `frame_system_prompts` (
	`frame_id` text(36) PRIMARY KEY NOT NULL,
	`hash` text NOT NULL,
	`updated_at` integer NOT NULL,
	`payload` text NOT NULL,
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `frame_branch_archives` (
	`frame_id` text(36) NOT NULL,
	`branch_id` text NOT NULL,
	`payload` text NOT NULL,
	`updated_at` integer NOT NULL,
	PRIMARY KEY(`frame_id`, `branch_id`),
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `skill_license_assents` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`org_id` text(255),
	`resource_key` text(255) NOT NULL,
	`skill_name` text(255) NOT NULL,
	`decision` text NOT NULL,
	`notice_version` text(64) NOT NULL,
	`notice_text` text NOT NULL,
	`created_at` integer NOT NULL
, `project_id` text(36));
CREATE TABLE `use_intent_declarations` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`org_id` text(255),
	`intent` text NOT NULL,
	`created_at` integer NOT NULL
);
CREATE TABLE `contact_email_decisions` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`decision` text NOT NULL,
	`email` text,
	`notice_version` text(64) NOT NULL,
	`notice_text` text NOT NULL,
	`created_at` integer NOT NULL
);
CREATE TABLE `marketplace_sources` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`slug` text(255) NOT NULL,
	`kind` text NOT NULL,
	`marketplace_name` text(255) NOT NULL,
	`pinned_sha` text(40) NOT NULL,
	`license` text(100) NOT NULL,
	`offered_skills` text,
	`created_at` integer NOT NULL,
	`last_imported_at` integer NOT NULL
);
CREATE TABLE `annotations` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`project_id` text(255) NOT NULL,
	`target_kind` text(16) NOT NULL,
	`target_key` text(4352) NOT NULL,
	`label_idx` integer NOT NULL,
	`content_checksum` text(64),
	`body` text NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer,
	FOREIGN KEY (`project_id`) REFERENCES `projects`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `session_seen_marks` (
	`root_frame_id` text(36) PRIMARY KEY NOT NULL,
	`seen_token` text(128) NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `routine_schedules` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`root_frame_id` text(36) NOT NULL,
	`owner_user_id` text(255) NOT NULL,
	`label` text(120),
	`on_tick` text NOT NULL,
	`every_minutes` integer NOT NULL,
	`enabled` integer DEFAULT false NOT NULL,
	`locked_at` integer,
	`paused_reason` text,
	`next_due` integer NOT NULL,
	`tick_count` integer DEFAULT 0 NOT NULL,
	`missed_ticks` integer DEFAULT 0 NOT NULL,
	`last_fire_at` integer,
	`last_ok_at` integer,
	`idle_streak` integer DEFAULT 0 NOT NULL,
	`last_results` text,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `compute_pending_terminate` (
	`sandbox_id` text(255) PRIMARY KEY NOT NULL,
	`provider` text(128) NOT NULL,
	`enqueued_at` integer NOT NULL,
	`attempts` integer DEFAULT 0 NOT NULL
);
CREATE TABLE `session_concurrency` (
	`root_frame_id` text(36) PRIMARY KEY NOT NULL,
	`max_concurrent` integer NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `safety_feedback` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`root_frame_id` text(36) NOT NULL,
	`user_id` text(255) NOT NULL,
	`type` text(64) NOT NULL,
	`model` text(255),
	`reason` text,
	`response_id` text(64),
	`context_snapshot` text,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `managed_endpoints` (
	`name` text(128) PRIMARY KEY NOT NULL,
	`url` text(2048) NOT NULL,
	`port` integer NOT NULL,
	`credential_name` text(128),
	`skill_name` text(128) NOT NULL,
	`start_script` text NOT NULL,
	`stop_script` text NOT NULL,
	`live_path` text(512) NOT NULL,
	`approved_script_hash` text(64) NOT NULL,
	`state` text(16) DEFAULT 'stopped' NOT NULL,
	`state_changed_at` integer,
	`last_error` text,
	`transcript` text,
	`created_at` integer NOT NULL
, `registered_by` text(255));
CREATE TABLE `frame_backfill_poison` (
  `frame_id` text(36) PRIMARY KEY NOT NULL,
  `fail_count` integer NOT NULL DEFAULT 0,
  `terminal` integer NOT NULL DEFAULT 0,
  `reason` text,
  `updated_at` integer NOT NULL
);
CREATE TABLE `credential_ask_decisions` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`provider` text(16) NOT NULL,
	`decision` text NOT NULL,
	`created_at` integer NOT NULL
);
CREATE TABLE "verification_checks" (
	`id` text(36) PRIMARY KEY NOT NULL,
	`root_frame_id` text(36) NOT NULL,
	`artifact_version_id` text(36),
	`claim_id` text(36),
	`claim` text,
	`verdict` text NOT NULL CHECK (`verdict` IN ('pass','warn','fail','inconclusive')),
	`severity` text(16),
	`evidence` text,
	`rebuttal` text,
	`reviewer_idx` integer,
	`reviewer_model` text(64),
	`reviewer_frame_id` text(36),
	`reviewer_kind` text(16),
	`source_ref` text NOT NULL,
	`resolution` text,
	`status` text NOT NULL DEFAULT 'open' CHECK (`status` IN ('open','claimed','resolved','unaddressed')),
	`reflag_count` integer,
	`created_at` integer NOT NULL,
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade,
	FOREIGN KEY (`claim_id`) REFERENCES `session_claims`(`id`) ON UPDATE no action ON DELETE set null
);
CREATE TABLE `package_mirror_credentials` (
	`id` text(36) PRIMARY KEY NOT NULL,
	`user_id` text(255) NOT NULL,
	`encrypted_value` text NOT NULL,
	`created_at` integer NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `frame_blobs` (
	`frame_id` text(36) NOT NULL,
	`kind` text NOT NULL,
	`updated_at` integer NOT NULL,
	`body` text NOT NULL,
	PRIMARY KEY(`frame_id`, `kind`),
	FOREIGN KEY (`frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `db_layout` (
	`key` text PRIMARY KEY NOT NULL,
	`value` text NOT NULL,
	`updated_at` integer NOT NULL
);
CREATE TABLE `system_prompt_bodies` (
	`hash` text(64) PRIMARY KEY NOT NULL,
	`created_at` integer NOT NULL,
	`body` text NOT NULL
);
CREATE TABLE `cell_source_log` (
	`execution_log_id` text(36) PRIMARY KEY NOT NULL,
	`frame_id` text(36) NOT NULL,
	`cell_index` integer NOT NULL,
	`language` text(20) NOT NULL,
	`exit_status` text(20) NOT NULL,
	`error_lineno` integer,
	`source` text NOT NULL
);
CREATE TABLE `session_use_cases` (
	`root_frame_id` text(36) NOT NULL,
	`use_case_id` text NOT NULL,
	`use_case_program` text NOT NULL,
	PRIMARY KEY(`root_frame_id`, `use_case_id`),
	FOREIGN KEY (`root_frame_id`) REFERENCES `frames`(`id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `byoc_sandbox_handles` (
	`sandbox_id` text(255) PRIMARY KEY NOT NULL,
	`provider` text(128) NOT NULL,
	`encrypted_handle` text NOT NULL,
	`endpoint` text NOT NULL,
	`tags` text NOT NULL,
	`job_key` text,
	`run_id` text,
	`harvested_at` integer,
	`created_at` integer NOT NULL,
	`expires_at` integer NOT NULL,
	`deleted_at` integer
);
CREATE TABLE `byoc_sandbox_copies` (
	`sandbox_id` text(255) NOT NULL,
	`direction` text(8) NOT NULL,
	`provider` text(128) NOT NULL,
	`job_key` text NOT NULL,
	`files` integer NOT NULL,
	`next` integer NOT NULL,
	`started_at` integer NOT NULL,
	`updated_at` integer NOT NULL,
	`ended_at` integer,
	`outcome` text(64),
	`done_bytes` text NOT NULL,
	`not_stored` text NOT NULL,
	PRIMARY KEY(`sandbox_id`, `direction`),
	FOREIGN KEY (`sandbox_id`) REFERENCES `byoc_sandbox_handles`(`sandbox_id`) ON UPDATE no action ON DELETE cascade
);
CREATE TABLE `byoc_sandbox_copy_plans` (
	`sandbox_id` text(255) NOT NULL,
	`direction` text(8) NOT NULL,
	`pairs` text NOT NULL,
	`renamed` text NOT NULL,
	`refused` text NOT NULL,
	`plan` text NOT NULL,
	PRIMARY KEY(`sandbox_id`, `direction`),
	FOREIGN KEY (`sandbox_id`,`direction`) REFERENCES `byoc_sandbox_copies`(`sandbox_id`,`direction`) ON UPDATE no action ON DELETE cascade
);
CREATE INDEX `ix_agent_skill_assignments_skill_id` ON `agent_skill_assignments` (`skill_id`);
CREATE INDEX `ix_agent_skill_assignments_agent_name` ON `agent_skill_assignments` (`agent_name`);
CREATE INDEX `ix_agent_skill_assignments_user_id` ON `agent_skill_assignments` (`user_id`);
CREATE UNIQUE INDEX `uq_agent_skill_user` ON `agent_skill_assignments` (`skill_id`,`agent_name`,`user_id`);
CREATE UNIQUE INDEX `agents_name_unique` ON `agents` (`name`);
CREATE INDEX `ix_agents_name` ON `agents` (`name`);
CREATE UNIQUE INDEX `anthropic_api_keys_user_id_unique` ON `anthropic_api_keys` (`user_id`);
CREATE INDEX `ix_anthropic_api_keys_user_id` ON `anthropic_api_keys` (`user_id`);
CREATE INDEX `ix_artifact_deps_version` ON `artifact_dependencies` (`artifact_version_id`);
CREATE INDEX `ix_artifact_deps_depends_on` ON `artifact_dependencies` (`depends_on_version_id`);
CREATE UNIQUE INDEX `uq_artifact_deps_version_pair` ON `artifact_dependencies` (`artifact_version_id`,`depends_on_version_id`);
CREATE INDEX `ix_artifact_folders_project_id` ON `artifact_folders` (`project_id`);
CREATE INDEX `ix_artifact_folders_parent_id` ON `artifact_folders` (`parent_id`);
CREATE INDEX `ix_artifact_folders_root_frame_id` ON `artifact_folders` (`root_frame_id`);
CREATE UNIQUE INDEX `ix_folders_project_parent_name` ON `artifact_folders` (`project_id`,`parent_id`,`name`);
CREATE INDEX `ix_folders_parent_order` ON `artifact_folders` (`parent_id`,`sort_order`);
CREATE INDEX `ix_folders_project_root_frame` ON `artifact_folders` (`project_id`,`root_frame_id`);
CREATE INDEX `ix_artifact_versions_artifact_id` ON `artifact_versions` (`artifact_id`);
CREATE INDEX `ix_artifact_versions_frame_id` ON `artifact_versions` (`frame_id`);
CREATE INDEX `ix_artifacts_project_id` ON `artifacts` (`project_id`);
CREATE INDEX `ix_artifacts_root_frame_id` ON `artifacts` (`root_frame_id`);
CREATE INDEX `ix_artifacts_frame_id` ON `artifacts` (`frame_id`);
CREATE INDEX `ix_artifacts_is_user_upload` ON `artifacts` (`is_user_upload`);
CREATE INDEX `ix_artifacts_folder_id` ON `artifacts` (`folder_id`);
CREATE INDEX `ix_artifacts_project_not_ephemeral` ON `artifacts` (`project_id`) WHERE is_ephemeral = 0;
CREATE INDEX `ix_artifacts_conversation_priority` ON `artifacts` (`project_id`,`root_frame_id`,`priority`);
CREATE INDEX `ix_cloud_credentials_user_id` ON `cloud_credentials` (`user_id`);
CREATE UNIQUE INDEX `uq_cloud_credentials_user_name` ON `cloud_credentials` (`user_id`,`name`);
CREATE INDEX `ix_compaction_archives_frame_id` ON `compaction_archives` (`frame_id`);
CREATE UNIQUE INDEX `uq_compaction_archives_frame_idx` ON `compaction_archives` (`frame_id`,`compaction_index`);
CREATE INDEX `ix_custom_agent_prompts_user_id` ON `custom_agent_prompts` (`user_id`);
CREATE INDEX `ix_custom_agent_prompts_agent_name` ON `custom_agent_prompts` (`agent_name`);
CREATE UNIQUE INDEX `uq_custom_agent_prompts_user_agent` ON `custom_agent_prompts` (`user_id`,`agent_name`);
CREATE INDEX `ix_custom_mcp_servers_user_id` ON `custom_mcp_servers` (`user_id`);
CREATE UNIQUE INDEX `uq_custom_mcp_servers_user_name` ON `custom_mcp_servers` (`user_id`,`name`);
CREATE INDEX `ix_custom_skills_user_id` ON `custom_skills` (`user_id`);
CREATE UNIQUE INDEX `uq_custom_skills_user_name` ON `custom_skills` (`user_id`,`name`);
CREATE INDEX `ix_events_frame_id` ON `events` (`frame_id`);
CREATE INDEX `ix_events_event_type` ON `events` (`event_type`);
CREATE INDEX `ix_events_timestamp` ON `events` (`timestamp`);
CREATE INDEX `ix_frames_parent_frame_id` ON `frames` (`parent_frame_id`);
CREATE INDEX `ix_frames_root_frame_id` ON `frames` (`root_frame_id`);
CREATE INDEX `ix_frames_agent_name` ON `frames` (`agent_name`);
CREATE INDEX `ix_frames_status` ON `frames` (`status`);
CREATE INDEX `ix_frames_project_id` ON `frames` (`project_id`);
CREATE INDEX `ix_frames_artifact_id` ON `frames` (`artifact_id`);
CREATE INDEX `ix_frames_created_at` ON `frames` (`created_at`);
CREATE INDEX `ix_frames_status_updated` ON `frames` (`status`,`updated_at`);
CREATE INDEX `ix_frames_root_by_project` ON `frames` (`project_id`,`created_at`) WHERE parent_frame_id IS NULL;
CREATE INDEX `ix_mcp_agent_assignments_mcp_server_id` ON `mcp_agent_assignments` (`mcp_server_id`);
CREATE INDEX `ix_mcp_agent_assignments_agent_name` ON `mcp_agent_assignments` (`agent_name`);
CREATE INDEX `ix_mcp_agent_assignments_user_id` ON `mcp_agent_assignments` (`user_id`);
CREATE UNIQUE INDEX `uq_mcp_agent_user` ON `mcp_agent_assignments` (`mcp_server_id`,`agent_name`,`user_id`);
CREATE INDEX `ix_notes_project_id` ON `notes` (`project_id`);
CREATE INDEX `ix_notes_target_frame_id` ON `notes` (`target_frame_id`);
CREATE INDEX `ix_notes_project_type` ON `notes` (`project_id`,`target_type`);
CREATE INDEX `ix_notes_frame_message` ON `notes` (`target_frame_id`,`target_message_index`);
CREATE INDEX `ix_notifications_sender_frame_id` ON `notifications` (`sender_frame_id`);
CREATE INDEX `ix_notifications_recipient_frame_id` ON `notifications` (`recipient_frame_id`);
CREATE INDEX `ix_notifications_root_frame_id` ON `notifications` (`root_frame_id`);
CREATE INDEX `ix_notifications_notification_type` ON `notifications` (`notification_type`);
CREATE INDEX `ix_notifications_recipient_unread` ON `notifications` (`recipient_frame_id`,`read_at`);
CREATE INDEX `ix_notifications_root_frame_type` ON `notifications` (`root_frame_id`,`notification_type`);
CREATE UNIQUE INDEX `oauth_tokens_mcp_server_id_unique` ON `oauth_tokens` (`mcp_server_id`);
CREATE INDEX `ix_oauth_tokens_user_id` ON `oauth_tokens` (`user_id`);
CREATE INDEX `ix_projects_user_id` ON `projects` (`user_id`);
CREATE INDEX `ix_projects_uploads_frame_id` ON `projects` (`uploads_frame_id`);
CREATE INDEX `ix_projects_user_updated` ON `projects` (`user_id`,`updated_at`);
CREATE INDEX `ix_user_secrets_user_id` ON `user_secrets` (`user_id`);
CREATE UNIQUE INDEX `uq_user_secrets_user_name` ON `user_secrets` (`user_id`,`name`);
CREATE INDEX `ix_host_grants_user_id` ON `host_grants` (`user_id`);
CREATE UNIQUE INDEX `uq_host_grants_user_path` ON `host_grants` (`user_id`,`host_path`);
CREATE INDEX `ix_execution_log_frame` ON `execution_log` (`frame_id`,`cell_index`);
CREATE INDEX `ix_host_call_log_by_cell` ON `host_call_log` (`execution_log_id`,`seq`);
CREATE INDEX `ix_directory_attachments_agent_name` ON `directory_attachments` (`agent_name`);
CREATE INDEX `ix_directory_attachments_user_id` ON `directory_attachments` (`user_id`);
CREATE INDEX `ix_mcp_tool_grants_user_id` ON `mcp_tool_grants` (`user_id`);
CREATE UNIQUE INDEX `ux_mcp_tool_grants_user_server_tool` ON `mcp_tool_grants` (`user_id`,`server_id`,`tool_name`);
CREATE UNIQUE INDEX `uq_compute_usage_job_id` ON `compute_usage` (`job_id`);
CREATE INDEX `ix_compute_usage_ended_at` ON `compute_usage` (`ended_at`);
CREATE INDEX `ix_compute_usage_started_at` ON `compute_usage` (`started_at`);
CREATE INDEX `ix_compute_usage_expires_at` ON `compute_usage` (`expires_at`);
CREATE INDEX `ix_user_agents_user_id` ON `user_agents` (`user_id`);
CREATE UNIQUE INDEX `uq_user_agents_user_name` ON `user_agents` (`user_id`,`name`);
CREATE INDEX `ix_bundled_agent_settings_user_id` ON `bundled_agent_settings` (`user_id`);
CREATE UNIQUE INDEX `uq_bundled_agent_settings_user_agent` ON `bundled_agent_settings` (`user_id`,`agent_name`);
CREATE INDEX `ix_compute_usage_state` ON `compute_usage` (`state`);
CREATE INDEX `ix_capability_settings_user_kind` ON `capability_settings` (`user_id`,`kind`);
CREATE INDEX `ix_frames_updated_at` ON `frames` (`updated_at`);
CREATE INDEX `ix_frames_project_task_summary` ON `frames` (`project_id`,`updated_at`) WHERE task_summary IS NOT NULL;
CREATE INDEX `ix_artifact_versions_parent_version_id` ON `artifact_versions` (`parent_version_id`);
CREATE INDEX `ix_artifacts_created_at` ON `artifacts` (`created_at`);
CREATE INDEX `mem_user_idx` ON `memories` (`user_id`,`superseded_by`);
CREATE INDEX `mem_subj_proj_idx` ON `memories` (`subject_project_id`);
CREATE INDEX `mem_subj_art_idx` ON `memories` (`subject_artifact_id`);
CREATE INDEX `ix_session_claims_root` ON `session_claims` (`root_frame_id`);
CREATE INDEX `ix_session_claims_frame` ON `session_claims` (`frame_id`);
CREATE UNIQUE INDEX `uq_artifact_versions_artifact_version` ON `artifact_versions` (`artifact_id`,`version_number`);
CREATE INDEX `mem_subj_frame_idx` ON `memories` (`subject_frame_id`);
CREATE INDEX `ix_transcript_annotations_root` ON `transcript_annotations` (`root_frame_id`);
CREATE INDEX ix_compute_usage_root_frame_id ON compute_usage (root_frame_id);
CREATE INDEX `mem_src_frame_idx` ON `memories` (`source_frame_id`);
CREATE INDEX `mem_subj_ver_idx` ON `memories` (`subject_version_id`);
CREATE INDEX `mem_superseded_idx` ON `memories` (`superseded_by`);
CREATE INDEX `ix_artifacts_latest_version_id` ON `artifacts` (`latest_version_id`);
CREATE INDEX `ix_frames_root_updated` ON `frames` (`root_frame_id`,`updated_at`);
CREATE INDEX `ix_content_snapshots_created_at` ON `content_snapshots` (`created_at`);
CREATE INDEX `ix_artifact_versions_lineage_snapshot_hash` ON `artifact_versions` (`lineage_snapshot_hash`);
CREATE INDEX `ix_artifact_versions_env_snapshot_hash` ON `artifact_versions` (`env_snapshot_hash`);
CREATE INDEX `ix_artifact_versions_slim_covering` ON `artifact_versions` (`id`,`artifact_id`,`version_number`,`frame_id`,`content_type`,`size_bytes`,`checksum`,`storage_path`,`created_at`,`agent_name`,`language`,`is_intermediate`,`parent_version_id`,`lineage_snapshot_hash`,`env_snapshot_hash`,`producing_cell_id`,`is_checkpoint`);
CREATE INDEX `ix_artifact_versions_artifact_version_id` ON `artifact_versions` (`artifact_id`,`version_number`,`id`);
CREATE INDEX `memcat_user_idx` ON `memory_categories` (`user_id`);
CREATE UNIQUE INDEX `memcat_user_name_idx` ON `memory_categories` (`user_id`,`name_lower`);
CREATE INDEX `mem_category_idx` ON `memories` (`category_id`);
CREATE UNIQUE INDEX `queued_user_messages_intent_id_unique` ON `queued_user_messages` (`intent_id`);
CREATE INDEX `ix_queued_user_messages_frame` ON `queued_user_messages` (`frame_id`);
CREATE INDEX `ix_skill_license_assents_user_resource` ON `skill_license_assents` (`user_id`,`resource_key`,`created_at`);
CREATE INDEX `ix_use_intent_declarations_user` ON `use_intent_declarations` (`user_id`,`created_at`);
CREATE INDEX `ix_frames_bench_name_search`
    ON `frames` (`project_id`,`name`,`task_summary`,`updated_at`,`agent_name`,`is_hidden`,`id`)
    WHERE parent_frame_id IS NULL AND task_summary IS NOT NULL;
CREATE INDEX `ix_frames_root_seq` ON `frames` (`root_frame_id`,`root_seq`);
CREATE INDEX `ix_contact_email_decisions_user` ON `contact_email_decisions` (`user_id`,`created_at`);
CREATE INDEX `ix_compute_usage_frame_id` ON `compute_usage` (`frame_id`);
CREATE UNIQUE INDEX `ux_marketplace_sources_user_slug` ON `marketplace_sources` (`user_id`,`slug`);
CREATE INDEX `ix_annotations_project_target` ON `annotations` (`project_id`,`target_key`);
CREATE UNIQUE INDEX `routine_schedules_root_frame_id_unique` ON `routine_schedules` (`root_frame_id`);
CREATE INDEX `ix_routine_due` ON `routine_schedules` (`next_due`) WHERE enabled = 1;
CREATE INDEX `ix_compute_usage_root_open` ON `compute_usage` (`root_frame_id`) WHERE ended_at IS NULL;
CREATE INDEX `ix_safety_feedback_root_frame_id` ON `safety_feedback` (`root_frame_id`);
CREATE INDEX `ix_safety_feedback_type` ON `safety_feedback` (`type`);
CREATE UNIQUE INDEX `ux_safety_feedback_root_frame_user_type` ON `safety_feedback` (`root_frame_id`,`user_id`,`type`);
CREATE UNIQUE INDEX `managed_endpoints_port_unique` ON `managed_endpoints` (`port`);
CREATE INDEX `ix_frames_vroot_cost`
  ON `frames` (coalesce(`root_frame_id`, `id`), `updated_at`, `total_cost`, `aux_cost`);
CREATE INDEX `ix_credential_ask_decisions_user` ON `credential_ask_decisions` (`user_id`,`provider`,`created_at`);
CREATE INDEX `ix_frame_messages_msg_uuid` ON `frame_messages` (`frame_id`, `msg_uuid`);
CREATE INDEX `ix_transcript_annotations_frame_id` ON `transcript_annotations` (`frame_id`);
CREATE INDEX `ix_verification_checks_root` ON `verification_checks` (`root_frame_id`);
CREATE INDEX `ix_verification_checks_status` ON `verification_checks` (`root_frame_id`,`status`);
CREATE INDEX `ix_verification_checks_claim` ON `verification_checks` (`claim_id`);
CREATE INDEX `ix_artifact_versions_checksum` ON `artifact_versions` (`checksum`,`size_bytes`);
CREATE UNIQUE INDEX `package_mirror_credentials_user_id_unique` ON `package_mirror_credentials` (`user_id`);
CREATE INDEX `ix_cell_source_log_frame` ON `cell_source_log` (`frame_id`,`cell_index`);
CREATE INDEX `ix_artifacts_project_created`
  ON `artifacts` (`project_id`, `created_at`) WHERE is_ephemeral = 0;
CREATE INDEX `ix_artifacts_project_image_probe`
  ON `artifacts` (`project_id`, `latest_version_id`, `is_ephemeral`, `filename`, `root_frame_id`);
CREATE INDEX `ix_artifact_versions_image_probe`
  ON `artifact_versions` (`id`, `is_intermediate`, `content_type`);
CREATE INDEX `ix_artifact_versions_producing_cell_id` ON `artifact_versions` (`producing_cell_id`);
CREATE INDEX `ix_frames_token_census`
  ON `frames` (
    coalesce(`root_frame_id`, `id`),
    `status`,
    `completed_at`,
    `updated_at`,
    `input_tokens`,
    `output_tokens`,
    `cache_read_tokens`,
    `cache_write_tokens`,
    `aux_input_tokens`,
    `aux_output_tokens`,
    `aux_cache_read_tokens`,
    `aux_cache_write_tokens`,
    `total_cost`,
    `aux_cost`,
    `token_class_usage`
  );
CREATE INDEX `ix_frames_tree_covering`
  ON `frames` (
    `root_frame_id`,
    `updated_at`,
    `status`,
    `parent_frame_id`,
    `is_hidden`,
    `id`,
    `root_seq`,
    `input_tokens`,
    `output_tokens`,
    `cache_read_tokens`,
    `cache_write_tokens`,
    `total_cost`,
    `aux_input_tokens`,
    `aux_output_tokens`,
    `aux_cache_read_tokens`,
    `aux_cache_write_tokens`,
    `aux_cost`
  );
