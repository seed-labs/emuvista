# frozen_string_literal: true

# EmuVista: interactions that Mastodon keeps no record of, taken from its API
# requests: opening a post or its thread, opening a profile, and unfollowing.
# See CreateEmuvistaImpressions for how db:prepare makes sure it runs.
class CreateEmuvistaEvents < ActiveRecord::Migration[8.1]
  def change
    create_table :emuvista_events do |t|
      t.bigint :account_id, null: false # who acted
      t.string :event_type, null: false # status_open, status_context, profile_open or unfollow
      t.bigint :status_id
      t.bigint :target_account_id # the post's author, or the profile or unfollowed account
      t.datetime :created_at, null: false

      t.index [:account_id, :created_at]
      t.index [:target_account_id, :created_at]
      t.index [:status_id]
    end
  end
end
