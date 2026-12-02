import { AuthFailure, requestAuth } from "@/lib/auth-client";
export type OTPOptions={enabled:boolean;email:boolean;sms:boolean};
export type Challenge={challenge_id:string;expires_in:number;resend_after:number};
export async function otpOptions():Promise<OTPOptions>{
  const value=await requestAuth("otp-options") as Partial<OTPOptions>|null;
  if(!value || typeof value.enabled!=="boolean" || typeof value.email!=="boolean" || typeof value.sms!=="boolean")throw new AuthFailure("UNAVAILABLE");
  return {enabled:value.enabled,email:value.email,sms:value.sms};
}
export async function otpMutation(endpoint:"otp-request"|"otp-verify"|"otp-register"|"password-reset",data:Record<string,unknown>):Promise<Record<string,unknown>> {
  const token=await requestAuth("csrf") as {data?:{csrf_token?:unknown}}|null;
  if(typeof token?.data?.csrf_token!=="string")throw new AuthFailure("CSRF_FAILED");
  const value=await requestAuth(endpoint,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":token.data.csrf_token},body:JSON.stringify(data)}) as {data?:unknown}|null;
  if(!value?.data || typeof value.data!=="object" || Array.isArray(value.data))throw new AuthFailure("UNAVAILABLE");
  return value.data as Record<string,unknown>;
}
export async function requestOTP(data:Record<string,unknown>):Promise<Challenge>{
  const value=await otpMutation("otp-request",data);
  if(typeof value.challenge_id!=="string" || !/^[0-9a-f-]{36}$/i.test(value.challenge_id) || value.expires_in!==60 || value.resend_after!==60)throw new AuthFailure("UNAVAILABLE");
  return value as Challenge;
}

export type EmailProof={purpose:"REGISTER"|"RESET_PASSWORD";verification_token:string;expires_in:number};
export async function verifyEmailOTP(challenge:Challenge,code:string,purpose:EmailProof["purpose"]):Promise<EmailProof>{
  const value=await otpMutation("otp-verify",{challenge_id:challenge.challenge_id,code});
  if(value.purpose!==purpose || typeof value.verification_token!=="string" || !/^[0-9a-f]{64}$/.test(value.verification_token) || value.expires_in!==300)throw new AuthFailure("UNAVAILABLE");
  return value as EmailProof;
}
