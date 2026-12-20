# frozen_string_literal: true

# EmuVista: an interaction that Mastodon keeps no record of, taken from a
# successful API request by a signed-in account (config/initializers/
# emuvista_events.rb). The for_you strategy uses status_context and
# profile_open as clicks and unfollow as negative feedback.
class Emuvista::Event < ApplicationRecord
  self.table_name = 'emuvista_events'

  # [controller, action] => [event type, parameter that names the post or account]
  REQUESTS = {
    %w(Api::V1::StatusesController show) => %w(status_open id),
    %w(Api::V1::Statuses::ContextsController show) => %w(status_context status_id),
    %w(Api::V1::Accounts::StatusesController index) => %w(profile_open account_id),
    %w(Api::V1::AccountsController unfollow) => %w(unfollow id),
  }.freeze

  # Profile requests that load more pages or pinned posts are not new opens.
  FOLLOW_UP_PARAMS = %w(max_id since_id min_id pinned).freeze

  def self.record_request(payload)
    event_type, param = REQUESTS[[payload[:controller], payload[:action]]]
    return if event_type.nil? || payload[:status] != 200

    params = payload[:params] || {}
    return if event_type == 'profile_open' && FOLLOW_UP_PARAMS.any? { |name| params[name].present? }

    id = params[param].to_i
    return if id.zero?

    account_id = account_id_for(payload[:request])
    return if account_id.nil?

    status_id = event_type.start_with?('status_') ? id : nil
    target_account_id = status_id ? Status.unscoped.where(id: status_id).pick(:account_id) : id

    create!(account_id: account_id, event_type: event_type, status_id: status_id,
            target_account_id: target_account_id, created_at: Time.now.utc)
  rescue => e
    # Recording must never break Mastodon's own API.
    Rails.logger.warn("EmuVista event not recorded: #{e.class}: #{e.message}")
  end

  # The account behind the request's OAuth token; the web interface uses one too.
  def self.account_id_for(request)
    return if request.nil?

    token = Doorkeeper::OAuth::Token.authenticate(request, *Doorkeeper.config.access_token_methods)
    return unless token&.accessible? && token.resource_owner_id

    User.where(id: token.resource_owner_id).pick(:account_id)
  end
end
