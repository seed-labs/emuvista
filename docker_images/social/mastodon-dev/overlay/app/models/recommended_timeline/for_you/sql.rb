# frozen_string_literal: true

# EmuVista: runs the for_you pipeline's SQL with named parameters (:name),
# quoted by ActiveRecord.
module RecommendedTimeline::ForYou::Sql
  private

  def select_rows(sql, **binds)
    connection = ActiveRecord::Base.connection
    connection.select_rows(ActiveRecord::Base.sanitize_sql_array([sql, binds]))
  end

  # The first column as keys and the second, as a float, as values.
  def select_hash(sql, **binds)
    select_rows(sql, **binds).to_h { |key, value| [key.to_i, value.to_f] }
  end
end
