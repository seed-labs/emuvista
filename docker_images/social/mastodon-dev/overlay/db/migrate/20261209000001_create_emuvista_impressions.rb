# frozen_string_literal: true

# EmuVista: one row for every post that the recommended timeline serves, with
# what the strategy knew about it. When a newer Mastodon schema.rb marks this
# migration as run without running it (on a fresh database), the db:prepare
# step in lib/tasks/emuvista.rake runs it.
class CreateEmuvistaImpressions < ActiveRecord::Migration[8.1]
  def change
    create_table :emuvista_impressions do |t|
      t.bigint :account_id, null: false # the viewer
      t.bigint :status_id, null: false
      t.bigint :author_id, null: false
      t.string :strategy, null: false
      t.string :session_id # the seed of the ranked list
      t.integer :position, null: false # 0-based place in the ranked list
      t.string :sources, array: true, default: [], null: false
      t.boolean :in_network
      t.float :score # weighted sum of the action probabilities
      t.float :rank_score # the score after reranking
      t.jsonb :features
      t.jsonb :probabilities
      t.datetime :created_at, null: false

      t.index [:account_id, :created_at]
      t.index [:author_id, :created_at]
      t.index [:status_id]
    end
  end
end
