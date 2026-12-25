# Normalizes only known safe shape drift in the PR review result.
# Unknown shapes are left untouched so the strict validator still rejects them.
def residual_risk_text:
  if type == "object" then
    (if (.risk | type) == "string" then .risk
     elif (.description | type) == "string" then .description
     elif (.message | type) == "string" then .message
     else null end)
  else null end;

def normalize_residual_risk:
  if type == "string" then .
  elif type == "object" then
    (residual_risk_text) as $text
    | if $text == null then .
      elif (.file | type) == "string" and (.file | length) > 0
      then "\(.file): \($text)"
      else $text end
  else . end;

if type == "object" and (.residual_risks | type) == "array"
then .residual_risks |= map(normalize_residual_risk)
else . end
