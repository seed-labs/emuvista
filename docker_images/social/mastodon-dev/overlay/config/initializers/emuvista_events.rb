# frozen_string_literal: true

# EmuVista: records the posts and profiles that accounts open, and their
# unfollows, from Mastodon's own API requests (see Emuvista::Event). It listens
# to Rails' controller notifications, so no Mastodon file is changed.
ActiveSupport::Notifications.subscribe('process_action.action_controller') do |*, payload|
  Emuvista::Event.record_request(payload)
end
